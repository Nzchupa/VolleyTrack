"""Track filtering, edit application and position post-processing (SPEC §5.6–§5.7).

Pure functions over Parquet-like rows. Filtering drops tracks that are too short or
mostly outside the play area and hides referee tracks; edit application turns raw
track numbers into final track ids; the positions pass projects foot points to court
metres, interpolates short gaps, Savitzky–Golay smooths, computes speed and marks
visibility.
DE: Reine Funktionen über Parquet-ähnliche Zeilen: Filterung, Edit-Anwendung und
Positions-Postprocessing (SPEC §5.6–§5.7).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import cv2
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from scipy.signal import savgol_filter

from volleytrack.cv.geometry import project_points
from volleytrack.cv.keypoints import foot_point, is_seated

# Play area = court + 1 m at the sides and 4 m behind each end line (SPEC §5.6). The
# sides are tight because benches and spectators sit along the side walls; servers
# need room behind the end line.
# DE: Spielbereich = Feld + 1 m seitlich und 4 m hinter jeder Grundlinie. Seitlich eng,
# weil Bänke und Zuschauer an den Seitenwänden sitzen; Aufschläger brauchen Platz hinten.
PLAY_AREA = (-1.0, 10.0, -4.0, 22.0)
# A track seated in at least this share of its judgeable frames is a bench/spectator.
# DE: Ein Track, der in mindestens diesem Anteil seiner bewertbaren Frames sitzt, ist
# Bank/Publikum.
SEATED_SHARE = 0.6

SPEED_CAP_MPS = 9.0
INTERPOLATE_GAP_S = 0.5
SMOOTH_WINDOW_S = 0.5
SMOOTH_POLYORDER = 2

POSITIONS_SCHEMA = pa.schema(
    [
        ("frame_idx", pa.int32()),
        ("t_s", pa.float64()),
        ("track_id", pa.string()),
        ("x_m", pa.float32()),
        ("y_m", pa.float32()),
        ("speed_mps", pa.float32()),
        ("visible", pa.bool_()),
        ("interpolated", pa.bool_()),
    ]
)


def foot_points(rows, homography: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Project each player's ground point (mid-ankles, else box bottom) to metres (x_m, y_m).

    DE: Bodenpunkt jedes Spielers (Knöchelmitte, sonst Box-Unterkante) in Meter projizieren.
    """
    centers = np.array([foot_point(r) for r in rows], dtype=np.float64).reshape(-1, 2)
    projected = project_points(homography, centers)
    return projected[:, 0], projected[:, 1]


def in_play_area(x_m: float, y_m: float) -> bool:
    return PLAY_AREA[0] <= x_m <= PLAY_AREA[1] and PLAY_AREA[2] <= y_m <= PLAY_AREA[3]


@dataclass
class FilterResult:
    kept_rows: list[dict]
    hidden_track_nos: list[int]
    seated_track_nos: list[int] = field(default_factory=list)


def filter_tracks(
    rows: list[dict],
    *,
    homography: np.ndarray,
    fps: float,
    min_duration_s: float = 1.0,
    min_in_play_ratio: float = 0.7,
) -> FilterResult:
    """Keep tracks with ≥70 % of foot points in the play area and duration ≥ 1 s.

    Tracks that sit (pose) in ≥ 60 % of their judgeable frames are dropped: on a court
    players stand, on the bench and in the stands people sit.
    Referee tracks (median position outside the sidelines within ±2 m of the net) are
    excluded and reported as hidden.
    DE: Tracks mit ≥70 % Fußpunkten im Spielbereich und ≥1 s behalten; Schiedsrichter
    (Median außerhalb der Seitenlinien, ±2 m ums Netz) als versteckt melden.
    """
    by_track: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        by_track[int(row["track_no"])].append(row)

    kept: list[dict] = []
    hidden: list[int] = []
    seated: list[int] = []
    for track_no, track_rows in by_track.items():
        xs, ys = foot_points(track_rows, homography)
        in_play = sum(in_play_area(float(x), float(y)) for x, y in zip(xs, ys, strict=True))
        if in_play / len(track_rows) < min_in_play_ratio:
            continue
        # Duration from the time span, not the row count: with stride 2 a track has
        # half as many rows as frames, so counting rows halved every duration.
        # DE: Dauer aus der Zeitspanne, nicht aus der Zeilenzahl (bei Stride 2 halbiert).
        t_values = [float(r["t_s"]) for r in track_rows]
        duration_s = max(t_values) - min(t_values) + 1.0 / fps
        if duration_s < min_duration_s:
            continue
        if seated_share(track_rows) >= SEATED_SHARE:
            seated.append(track_no)
            continue
        median_x = float(np.median(xs))
        median_y = float(np.median(ys))
        if not (0.0 <= median_x <= 9.0) and (7.0 <= median_y <= 11.0):
            hidden.append(track_no)
            continue
        kept.extend(track_rows)
    return FilterResult(kept_rows=kept, hidden_track_nos=hidden, seated_track_nos=seated)


def seated_share(rows: list[dict]) -> float:
    """Share of frames with a seated pose among frames where the pose can be judged.

    DE: Anteil sitzender Frames unter den Frames, in denen die Pose bewertbar ist.
    """
    votes = [v for v in (is_seated(r) for r in rows) if v is not None]
    return sum(votes) / len(votes) if votes else 0.0


def apply_edits(rows: list[dict], edits: list[dict]) -> list[dict]:
    """Apply an append-only edit log (merge/split/delete/restore) to raw track rows.

    Returns rows with a string ``track_id`` instead of ``track_no``; deleted tracks are
    dropped. Edits are applied in order, so an undone edit is simply absent from the list.
    DE: Das append-only Edit-Log (merge/split/delete/restore) auf die Track-Zeilen anwenden.
    """

    class _Group:
        def __init__(self, track_id: str, rows: list[dict]) -> None:
            self.track_id = track_id
            self.rows = rows
            self.deleted = False

    groups: dict[int, _Group] = {}
    for row in rows:
        track_no = int(row["track_no"])
        groups.setdefault(track_no, _Group(str(track_no), [])).rows.append(row)

    counter = 0
    for edit in edits:
        op = edit["op"]
        if op == "merge":
            nos = [int(n) for n in edit["track_nos"]]
            counter += 1
            merged = _Group(f"m{counter}", [])
            for n in nos:
                group = groups.get(n)
                if group is not None:
                    merged.rows.extend(group.rows)
                    group.deleted = True
            groups[counter + 10_000] = merged
        elif op == "split":
            n = int(edit["track_no"])
            frame = int(edit["frame_idx"])
            group = groups.get(n)
            if group is None:
                continue
            left = _Group(f"{group.track_id}a", [r for r in group.rows if r["frame_idx"] < frame])
            right = _Group(f"{group.track_id}b", [r for r in group.rows if r["frame_idx"] >= frame])
            group.deleted = True
            counter += 1
            groups[20_000 + counter] = left
            groups[30_000 + counter] = right
        elif op == "delete":
            n = int(edit["track_no"])
            if n in groups:
                groups[n].deleted = True
        elif op == "restore":
            n = int(edit["track_no"])
            if n in groups:
                groups[n].deleted = False

    out: list[dict] = []
    for group in groups.values():
        if group.deleted or not group.rows:
            continue
        for row in group.rows:
            new_row = dict(row)
            new_row.pop("track_no", None)
            new_row["track_id"] = group.track_id
            out.append(new_row)
    return out


def _visible_in_polygon(x_m: float, y_m: float, polygon: np.ndarray) -> bool:
    if len(polygon) < 3:
        return False
    return cv2.pointPolygonTest(polygon.astype(np.float32), (float(x_m), float(y_m)), False) >= 0


def _smooth_window(fps: float, n_samples: int) -> int:
    window = int(round(SMOOTH_WINDOW_S * fps))
    if window % 2 == 0:
        window += 1
    window = max(SMOOTH_POLYORDER + 1, min(window, n_samples))
    if window % 2 == 0:
        window -= 1
    return max(SMOOTH_POLYORDER + 1, window)


def compute_positions(
    rows: list[dict],
    *,
    homography: np.ndarray,
    visible_polygon: np.ndarray,
    fps: float,
    camera_motion_segments: list | None = None,
) -> list[dict]:
    """Full position pass (SPEC §5.7): project → interpolate → smooth → speed → visible.

    ``rows`` must already carry a ``track_id``. Gaps ≤ 0.5 s are filled linearly and marked
    ``interpolated``; longer gaps stay missing. Speed above the cap is kept but marked via
    ``speed_mps`` (stats exclude it).
    DE: Voller Positionslauf (SPEC §5.7).
    """
    by_track: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_track[row["track_id"]].append(row)

    max_gap_frames = max(1, int(round(INTERPOLATE_GAP_S * fps)))
    positions: list[dict] = []

    for track_id, track_rows in by_track.items():
        track_rows = sorted(track_rows, key=lambda r: int(r["frame_idx"]))
        # Build the sample series with interpolation of short gaps.
        series: list[dict] = []
        for a, b in zip(track_rows, track_rows[1:], strict=False):
            if not series:
                series.append(a)
            fa, fb = int(a["frame_idx"]), int(b["frame_idx"])
            if fb - fa > max_gap_frames:
                series.append(None)  # break marker
                series.append(b)
            else:
                series.append(b)
        if not series:
            series = list(track_rows)

        # Split into contiguous segments on break markers and process each.
        segments: list[list[dict]] = []
        current: list[dict] = []
        for item in series:
            if item is None:
                if current:
                    segments.append(current)
                current = []
            else:
                current.append(item)
        if current:
            segments.append(current)

        for segment in segments:
            frame_idxs = [int(r["frame_idx"]) for r in segment]
            xs, ys = foot_points(segment, homography)

            # Interpolate missing frames within each segment.
            full_x: list[float] = [float(xs[0])]
            full_y: list[float] = [float(ys[0])]
            full_frame: list[int] = [frame_idxs[0]]
            full_interp: list[bool] = [False]
            for i in range(len(segment) - 1):
                fa, fb = frame_idxs[i], frame_idxs[i + 1]
                for f in range(fa + 1, fb + 1):
                    if f == fb:
                        full_x.append(float(xs[i + 1]))
                        full_y.append(float(ys[i + 1]))
                        full_frame.append(fb)
                        full_interp.append(False)
                    else:
                        frac = (f - fa) / (fb - fa)
                        full_x.append(float(xs[i]) + frac * (float(xs[i + 1]) - float(xs[i])))
                        full_y.append(float(ys[i]) + frac * (float(ys[i + 1]) - float(ys[i])))
                        full_frame.append(f)
                        full_interp.append(True)

            if len(full_x) >= SMOOTH_POLYORDER + 1:
                window = _smooth_window(fps, len(full_x))
                smooth_x = savgol_filter(np.asarray(full_x), window, SMOOTH_POLYORDER)
                smooth_y = savgol_filter(np.asarray(full_y), window, SMOOTH_POLYORDER)
            else:
                smooth_x = np.asarray(full_x)
                smooth_y = np.asarray(full_y)

            for i in range(len(full_frame)):
                if i < len(full_frame) - 1:
                    dt = (full_frame[i + 1] - full_frame[i]) / fps
                    speed = (
                        np.hypot(smooth_x[i + 1] - smooth_x[i], smooth_y[i + 1] - smooth_y[i]) / dt
                        if dt > 0
                        else 0.0
                    )
                else:
                    speed = 0.0
                x_m, y_m = float(smooth_x[i]), float(smooth_y[i])
                visible = _visible_in_polygon(x_m, y_m, visible_polygon)
                if camera_motion_segments and visible:
                    for segment_frame in camera_motion_segments:
                        if segment_frame.frame_start <= full_frame[i] <= segment_frame.frame_end:
                            visible = False
                            break
                positions.append(
                    {
                        "frame_idx": full_frame[i],
                        "t_s": full_frame[i] / fps,
                        "track_id": track_id,
                        "x_m": x_m,
                        "y_m": y_m,
                        "speed_mps": speed,
                        "visible": visible,
                        "interpolated": full_interp[i],
                    }
                )
    return positions


def write_positions(positions: list[dict], path) -> None:
    """Write positions to ``positions.parquet`` (SPEC §4.3)."""
    table = pa.Table.from_pylist(positions, schema=POSITIONS_SCHEMA)
    pq.write_table(table, path)


def _lerp_keypoints(kp_a, kp_b, frac: float) -> list[float] | None:
    """Interpolate flat keypoints; a point stays only if visible at both ends (min conf).

    DE: Flache Punkte interpolieren; ein Punkt bleibt nur, wenn an beiden Enden sichtbar.
    """
    if kp_a is None or kp_b is None:
        return None
    a = np.asarray(kp_a, dtype=np.float32).reshape(-1, 3)
    b = np.asarray(kp_b, dtype=np.float32).reshape(-1, 3)
    out = a + frac * (b - a)
    out[:, 2] = np.minimum(a[:, 2], b[:, 2])
    return out.reshape(-1).tolist()


def fill_box_gaps(rows: list[dict], *, max_gap_frames: int) -> list[dict]:
    """Linearly interpolate pixel boxes inside short gaps of each raw track (for display).

    ByteTrack only outputs a track on frames where it matched a detection, so a box
    vanishes whenever the detector misses a player for a frame or two (and on every
    other frame with stride 2). Gaps of at most ``max_gap_frames`` missing frames are
    filled; filled rows carry ``interpolated=True``. Input rows are not modified — raw
    tracks stay immutable, this is applied on read.
    DE: Pixelboxen in kurzen Lücken jedes Roh-Tracks linear interpolieren (für die
    Anzeige). Eingabezeilen bleiben unverändert — wird beim Lesen angewendet.
    """
    by_track: dict[object, list[dict]] = defaultdict(list)
    for row in rows:
        by_track[row["track_no"]].append(row)

    out: list[dict] = []
    for track_rows in by_track.values():
        track_rows.sort(key=lambda r: int(r["frame_idx"]))
        for a, b in zip(track_rows, track_rows[1:], strict=False):
            out.append({**a, "interpolated": False})
            fa, fb = int(a["frame_idx"]), int(b["frame_idx"])
            missing = fb - fa - 1
            if missing <= 0 or missing > max_gap_frames:
                continue
            for f in range(fa + 1, fb):
                frac = (f - fa) / (fb - fa)
                filled = {
                    key: float(a[key]) + frac * (float(b[key]) - float(a[key]))
                    for key in ("t_s", "x1", "y1", "x2", "y2")
                }
                out.append(
                    {
                        **filled,
                        "frame_idx": f,
                        "track_no": a["track_no"],
                        "conf": 0.0,
                        "kp": _lerp_keypoints(a.get("kp"), b.get("kp"), frac),
                        "interpolated": True,
                    }
                )
        out.append({**track_rows[-1], "interpolated": False})
    return out
