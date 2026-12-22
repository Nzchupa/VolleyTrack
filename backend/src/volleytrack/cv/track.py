"""Tracking: ByteTrack pass over detection parts → tracks_raw.parquet.

Re-runnable without re-detection (different tracker params). For stride > 1 the
frame_rate passed to ByteTrack must be ``proxy_fps / stride`` (SPEC §5.5).
DE: Tracking: ByteTrack-Lauf über die Detektions-Parts → tracks_raw.parquet.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from volleytrack.cv.anchors import BOOST_WINDOW_S, Anchor, boost_confidences, clicks_by_frame
from volleytrack.cv.edits import TrackTable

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
    anchors: list[Anchor] | None = None,
) -> TrackSummary:
    """Run ByteTrack over detection parts and write ``tracks_raw.parquet``.

    Frames are fed to ByteTrack in order. A processed frame with zero detections is
    absent from the parquet, so it is fed as an empty frame (every ``stride``-th frame):
    otherwise lost tracks would not age and Kalman predictions would skip time.
    DE: ByteTrack über die Detektions-Parts laufen lassen und ``tracks_raw.parquet``
    schreiben. Verarbeitete Frames ohne Erkennung werden als leere Frames eingespeist.

    ``anchors`` (players clicked by the owner) raise the confidence of the box under each
    click for about a second, so ByteTrack starts a track there even for a weak far
    player. The stored ``conf`` stays the detector's own value.
    DE: ``anchors`` (angeklickte Spieler) heben die Konfidenz der Box unter dem Klick
    für etwa eine Sekunde an, damit ByteTrack dort einen Track startet. Gespeichert
    wird die Konfidenz des Detektors.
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
    parts = sorted(detections_dir.glob("part-*.parquet"))
    if not parts:
        raise ValueError(f"no detection parts in {detections_dir}")

    rows: list[dict] = []
    track_ids_seen: set[int] = set()
    frames = 0

    for part in parts:
        table = pq.read_table(part)
        if table.num_rows == 0:
            continue
        fidx = table.column("frame_idx").to_numpy()
        t_s = table.column("t_s").to_numpy()
        x1 = table.column("x1").to_numpy()
        y1 = table.column("y1").to_numpy()
        x2 = table.column("x2").to_numpy()
        y2 = table.column("y2").to_numpy()
        conf = table.column("conf").to_numpy()
        # Keypoints are absent in parts written before pose detection.
        # DE: In Parts von vor der Pose-Erkennung fehlen die Punkte.
        kp = table.column("kp").to_pylist() if "kp" in table.column_names else [None] * len(fidx)

        n = len(fidx)
        i = 0
        while i < n:
            j = i + 1
            while j < n and fidx[j] == fidx[i]:
                j += 1
            if prev_frame is not None:
                for _ in range(prev_frame + stride, int(fidx[i]), stride):
                    tracker.update_with_detections(empty)
                    frames += 1
            prev_frame = int(fidx[i])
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
            frame_ts = float(t_s[i])
            if tracked.tracker_id is not None and len(tracked) > 0:
                for box, tracker_id, src_row in zip(
                    tracked.xyxy,
                    tracked.tracker_id,
                    tracked.data["row"],
                    strict=True,
                ):
                    track_no = int(tracker_id)
                    track_ids_seen.add(track_no)
                    rows.append(
                        {
                            "frame_idx": int(fidx[i]),
                            "t_s": frame_ts,
                            "track_no": track_no,
                            "x1": float(box[0]),
                            "y1": float(box[1]),
                            "x2": float(box[2]),
                            "y2": float(box[3]),
                            # The detector's score, not the anchor boost.
                            # DE: Die Konfidenz des Detektors, nicht die Anker-Anhebung.
                            "conf": float(conf[int(src_row)]),
                            "kp": kp[int(src_row)],
                        }
                    )
            frames += 1
            i = j

    tracks_path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=_SCHEMA), tracks_path)

    return TrackSummary(tracks=len(track_ids_seen), frames=frames, boxes=len(rows))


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
