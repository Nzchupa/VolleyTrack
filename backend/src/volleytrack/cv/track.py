"""Tracking: ByteTrack pass over detection parts → tracks_raw.parquet.

Re-runnable without re-detection (different tracker params). For stride > 1 the
frame_rate passed to ByteTrack must be ``proxy_fps / stride`` (SPEC §5.5).
DE: Tracking: ByteTrack-Lauf über die Detektions-Parts → tracks_raw.parquet.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.optimize import linear_sum_assignment

from volleytrack.cv.anchors import BOOST_WINDOW_S, Anchor, boost_confidences, clicks_by_frame
from volleytrack.cv.edits import TrackTable
from volleytrack.cv.rows import ROW_GROUP_SIZE

_SCHEMA = pa.schema(
    [
        ("frame_idx", pa.int32()),
        ("t_s", pa.float64()),
        ("track_no", pa.int32()),
        ("x1", pa.float32()),
        ("y1", pa.float32()),
        ("x2", pa.float32()),
        ("y2", pa.float32()),
        ("conf", pa.float32()),
        ("kp", pa.list_(pa.float32(), 51)),
    ]
)


# ByteTrack settings (SPEC §5.5). The detector keeps boxes down to conf 0.1 so that
# ByteTrack's second association stage can hold a track through a weak detection
# (partly hidden player); new tracks still need ``TRACK_ACTIVATION_THRESHOLD + 0.1``.
# DE: Der Detektor behält Boxen ab conf 0.1, damit ByteTracks zweite Zuordnungsstufe
# einen Track über eine schwache Erkennung halten kann; neue Tracks brauchen weiter
# ``TRACK_ACTIVATION_THRESHOLD + 0.1``.
# Lowered from 0.25 (new tracks from 0.35 → 0.28): the far back row behind the net got no
# tracks in the owner's GoPro test, most likely because their scores stay below the old
# start bar. Ghosts from the lower bar are caught by the longer confirmation below and by
# the 1 s minimum in postprocess.
# DE: Von 0,25 gesenkt (neue Tracks ab 0,28 statt 0,35): die hintere Reihe hinter dem
# Netz bekam keine Tracks. Geister fängt die längere Bestätigung und das 1-s-Minimum ab.
TRACK_ACTIVATION_THRESHOLD = 0.18
# How long a lost track waits to be re-found (occlusion at the net, crossing players).
# DE: Wie lange ein verlorener Track auf Wiederfindung wartet (Verdeckung am Netz).
LOST_TRACK_BUFFER_S = 2.0
MINIMUM_MATCHING_THRESHOLD = 0.8
# A track must be seen this long before it gets an id — suppresses one-frame ghosts.
# DE: So lange muss ein Track gesehen werden, bevor er eine ID bekommt (gegen Geister).
MIN_CONFIRM_S = 0.3


# Same person on two samples of a break: box centres at most this many box heights apart
# (0.6 ≈ 1.1 m, a brisk walk at 3 samples per second) and heights within this ratio.
# DE: Dieselbe Person in zwei Samples einer Pause: Boxmitten höchstens so viele Boxhöhen
# auseinander (0,6 ≈ 1,1 m) und Höhen in diesem Verhältnis.
BREAK_MATCH_DISTANCE = 0.6
BREAK_MATCH_HEIGHT_RATIO = 0.7


@dataclass
class TrackSummary:
    tracks: int
    frames: int
    boxes: int


def make_tracker(frame_rate: float):
    """ByteTrack configured in seconds, so the behaviour does not depend on fps/stride.

    supervision rescales ``lost_track_buffer`` by ``frame_rate / 30``, so the buffer is
    given in 30-fps frames.
    DE: ByteTrack in Sekunden konfiguriert, unabhängig von fps/Stride.
    """
    from supervision import ByteTrack

    return ByteTrack(
        track_activation_threshold=TRACK_ACTIVATION_THRESHOLD,
        lost_track_buffer=max(1, round(LOST_TRACK_BUFFER_S * 30)),
        minimum_matching_threshold=MINIMUM_MATCHING_THRESHOLD,
        frame_rate=max(1, round(frame_rate)),
        minimum_consecutive_frames=max(1, round(MIN_CONFIRM_S * frame_rate)),
    )


def track_video(
    detections_dir: Path,
    tracks_path: Path,
    *,
    frame_rate: float,
    stride: int = 1,
    max_sparse_frames: int = 0,
    anchors: list[Anchor] | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> TrackSummary:
    """Run ByteTrack over detection parts and write ``tracks_raw.parquet``.

    Frames are fed to ByteTrack in order. A processed frame with zero detections is
    absent from the parquet, so it is fed as an empty frame (every ``stride``-th frame):
    otherwise lost tracks would not age and Kalman predictions would skip time.
    DE: ByteTrack über die Detektions-Parts laufen lassen und ``tracks_raw.parquet``
    schreiben. Verarbeitete Frames ohne Erkennung werden als leere Frames eingespeist.

    ``max_sparse_frames``: samples up to this many frames apart are a break looked at less
    often ("eco" preset), not missed people. ByteTrack loses everyone who walks between such
    samples, so it is given the steps in between, interpolated. They only guide the tracker
    and are never written.
    DE: ``max_sparse_frames``: Samples mit höchstens so vielen Frames Abstand sind eine
    ausgedünnte Pause ("eco"). ByteTrack verliert dabei jeden Gehenden und bekommt daher
    interpolierte Zwischenschritte. Sie lenken nur den Tracker und werden nie geschrieben.

    ``anchors`` (players clicked by the owner) raise the confidence of the box under each
    click for about a second, so ByteTrack starts a track there even for a weak far
    player. The stored ``conf`` stays the detector's own value.
    DE: ``anchors`` (angeklickte Spieler) heben die Konfidenz der Box unter dem Klick
    für etwa eine Sekunde an, damit ByteTrack dort einen Track startet. Gespeichert
    wird die Konfidenz des Detektors.

    ``progress_callback(frame, last_frame)`` may raise to stop. Rows are written part by
    part, so memory does not grow with the length of the video.
    DE: Der Callback darf zum Abbrechen eine Ausnahme werfen. Zeilen werden Part für Part
    geschrieben, der Speicher wächst nicht mit der Videolänge.
    """
    from supervision import Detections as SVDetections

    tracker = make_tracker(frame_rate)
    # supervision counts track ids per process; start every video at 1.
    # DE: supervision zählt Track-IDs je Prozess; jedes Video beginnt bei 1.
    tracker.reset()
    clicks = clicks_by_frame(
        anchors or [], window_frames=max(1, round(BOOST_WINDOW_S * frame_rate * stride))
    )
    empty = SVDetections(
        xyxy=np.empty((0, 4), dtype=np.float32),
        confidence=np.empty(0, dtype=np.float32),
        class_id=np.empty(0, dtype=int),
    )
    prev_frame: int | None = None
    prev_boxes = np.empty((0, 5), dtype=np.float32)
    parts = sorted(detections_dir.glob("part-*.parquet"))
    if not parts:
        raise ValueError(f"no detection parts in {detections_dir}")

    track_ids_seen: set[int] = set()
    frames = 0
    boxes = 0
    last_frame = _last_frame(parts)
    tracks_path.parent.mkdir(parents=True, exist_ok=True)
    with pq.ParquetWriter(tracks_path, _SCHEMA) as writer:
        for part in parts:
            # Source row, track number and box of every tracked detection of this part.
            # DE: Quellzeile, Tracknummer und Box jeder zugeordneten Erkennung dieses Parts.
            src_rows: list[np.ndarray] = []
            track_nos: list[np.ndarray] = []
            tracked_boxes: list[np.ndarray] = []
            table = pq.read_table(part)
            if table.num_rows == 0:
                continue
            fidx = table.column("frame_idx").to_numpy()
            x1 = table.column("x1").to_numpy()
            y1 = table.column("y1").to_numpy()
            x2 = table.column("x2").to_numpy()
            y2 = table.column("y2").to_numpy()
            conf = table.column("conf").to_numpy()

            n = len(fidx)
            i = 0
            while i < n:
                j = i + 1
                while j < n and fidx[j] == fidx[i]:
                    j += 1
                boxes_now = np.stack([a[i:j] for a in (x1, y1, x2, y2, conf)], axis=1)
                if prev_frame is not None:
                    frame = int(fidx[i])
                    between = range(prev_frame + stride, frame, stride)
                    sparse = 0 < len(between) and frame - prev_frame <= max_sparse_frames
                    pairs = _same_people(prev_boxes, boxes_now) if sparse else None
                    for skipped in between:
                        step = empty
                        if pairs is not None and len(pairs[0]):
                            share = (skipped - prev_frame) / (frame - prev_frame)
                            mixed = (1 - share) * pairs[0] + share * pairs[1]
                            step = SVDetections(
                                xyxy=mixed[:, :4].astype(np.float32),
                                confidence=mixed[:, 4].astype(np.float32),
                                class_id=np.zeros(len(mixed), dtype=int),
                            )
                        tracker.update_with_detections(step)
                        frames += 1
                prev_frame = int(fidx[i])
                prev_boxes = boxes_now
                xyxy = np.stack([x1[i:j], y1[i:j], x2[i:j], y2[i:j]], axis=1).astype(np.float32)
                frame_conf = conf[i:j].astype(np.float32)
                frame_clicks = clicks.get(int(fidx[i]))
                if frame_clicks:
                    frame_conf = boost_confidences(xyxy, frame_conf, frame_clicks)
                tracked = tracker.update_with_detections(
                    SVDetections(
                        xyxy=xyxy,
                        confidence=frame_conf,
                        class_id=np.zeros(j - i, dtype=int),
                        # Carries the input row through ByteTrack's filtering and reordering.
                        # DE: Trägt die Eingabezeile durch ByteTracks Filterung/Umordnung.
                        data={"row": np.arange(i, j)},
                    )
                )
                # ByteTrack returns only the detections it matched to a track, in its own
                # order, so read boxes from ``tracked`` — never index the input arrays with
                # its positions (that was an IndexError when some boxes stayed unmatched).
                # DE: ByteTrack liefert nur zugeordnete Erkennungen in eigener Reihenfolge,
                # daher Boxen aus ``tracked`` lesen, nie die Eingabe-Arrays damit indizieren.
                if tracked.tracker_id is not None and len(tracked) > 0:
                    src_rows.append(np.asarray(tracked.data["row"], dtype=np.int64))
                    track_nos.append(np.asarray(tracked.tracker_id, dtype=np.int32))
                    tracked_boxes.append(np.asarray(tracked.xyxy, dtype=np.float32))
                if progress_callback is not None and frames % 200 == 0:
                    progress_callback(prev_frame, last_frame)
                frames += 1
                i = j

            if src_rows:
                nos = np.concatenate(track_nos)
                tracked_rows = _tracked_table(
                    table, np.concatenate(src_rows), nos, np.concatenate(tracked_boxes)
                )
                writer.write_table(tracked_rows, row_group_size=ROW_GROUP_SIZE)
                track_ids_seen.update(nos.tolist())
                boxes += len(nos)

    return TrackSummary(tracks=len(track_ids_seen), frames=frames, boxes=boxes)


def _same_people(before: np.ndarray, after: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Rows ``[x1, y1, x2, y2, conf]`` of the same people in two samples, in pairs.

    DE: Zeilen derselben Personen in zwei Samples, paarweise.
    """
    if not len(before) or not len(after):
        return before[:0], after[:0]
    height_a = (before[:, 3] - before[:, 1])[:, None]
    height_b = (after[:, 3] - after[:, 1])[None, :]
    larger = np.maximum(np.maximum(height_a, height_b), 1e-6)
    centre_a = (before[:, :2] + before[:, 2:4]) / 2
    centre_b = (after[:, :2] + after[:, 2:4]) / 2
    distance = np.linalg.norm(centre_a[:, None] - centre_b[None], axis=2) / larger
    possible = (distance <= BREAK_MATCH_DISTANCE) & (
        np.minimum(height_a, height_b) / larger >= BREAK_MATCH_HEIGHT_RATIO
    )
    a, b = linear_sum_assignment(np.where(possible, distance, 1e3))
    ok = possible[a, b]
    return before[a[ok]], after[b[ok]]


def _last_frame(parts: list[Path]) -> int:
    for part in reversed(parts):
        frames = pq.read_table(part, columns=["frame_idx"]).column("frame_idx")
        if len(frames):
            return int(frames[-1].as_py())
    return 0


def _tracked_table(
    detections: pa.Table, src_rows: np.ndarray, track_nos: np.ndarray, boxes: np.ndarray
) -> pa.Table:
    """Rows of ``tracks_raw.parquet``: the detections with their track number and box.

    ``conf`` stays the detector's own score, not the anchor boost. Keypoints are absent in
    parts written before pose detection.
    DE: ``conf`` bleibt die Konfidenz des Detektors, nicht die Anker-Anhebung. In Parts von
    vor der Pose-Erkennung fehlen die Punkte.
    """
    picked = detections.take(pa.array(src_rows))
    columns = {
        "frame_idx": picked.column("frame_idx"),
        "t_s": picked.column("t_s"),
        "track_no": pa.array(track_nos),
        **{name: pa.array(boxes[:, i]) for i, name in enumerate(("x1", "y1", "x2", "y2"))},
        "conf": picked.column("conf"),
        "kp": picked.column("kp")
        if "kp" in picked.column_names
        else pa.nulls(len(src_rows), _SCHEMA.field("kp").type),
    }
    return pa.table(columns).select(_SCHEMA.names).cast(_SCHEMA)


def read_track_table(path: Path) -> TrackTable:
    """Frame, track number and box columns of ``tracks_raw.parquet`` as arrays.

    DE: Frame-, Tracknummer- und Box-Spalten von ``tracks_raw.parquet`` als Arrays.
    """
    table = pq.read_table(path, columns=["frame_idx", "track_no", "x1", "y1", "x2", "y2"])
    return TrackTable(
        frame_idx=table.column("frame_idx").to_numpy(),
        track_no=table.column("track_no").to_numpy(),
        boxes=np.stack([table.column(c).to_numpy() for c in ("x1", "y1", "x2", "y2")], axis=1),
    )
