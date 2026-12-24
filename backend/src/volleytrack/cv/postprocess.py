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
from collections.abc import Callable
from dataclasses import dataclass, field

import cv2
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from volleytrack.cv.edits import replay
from volleytrack.cv.geometry import Court, CourtMap
from volleytrack.cv.keypoints import ankles_seen, foot_point, foot_points_px, seated_votes
from volleytrack.cv.rows import Rows, write_parquet
from volleytrack.cv.smoothing import floor_information, jumps, path_sigma_m, smooth_path, standing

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
        # Bridged across a longer gap (player hidden or out of the picture): an estimate,
        # left out of max speed and sprints.
        # DE: Über eine längere Lücke überbrückt (Spieler verdeckt/außerhalb): eine
        # Schätzung, zählt nicht für Höchstgeschwindigkeit und Sprints.
        ("estimated", pa.bool_()),
        # Standing on the spot: jitter there is not a walk (SPEC §5.9, distance).
        # DE: Steht auf der Stelle: Zittern dort ist kein Weg (SPEC §5.9, Distanz).
        ("still", pa.bool_()),
    ]
)

# Gaps of one player (same slot, or same track) up to this long are bridged by an
# estimate; longer ones stay empty.
# DE: Lücken eines Spielers (gleicher Slot oder Track) bis zu dieser Länge werden
# geschätzt überbrückt; längere bleiben leer.
ESTIMATE_GAP_S = 4.0
# The end velocities of a bridge are fitted over this window and capped (foot jitter).
# DE: Endgeschwindigkeiten einer Brücke über dieses Fenster geschätzt und begrenzt.
ESTIMATE_VELOCITY_WINDOW_S = 0.4
ESTIMATE_MAX_SPEED_MPS = 6.0


def foot_points(rows: Rows | list[dict], homography: Court) -> tuple[np.ndarray, np.ndarray]:
    """Project each player's ground point (mid-ankles, else box bottom) to metres (x_m, y_m).

    DE: Bodenpunkt jedes Spielers (Knöchelmitte, sonst Box-Unterkante) in Meter projizieren.
    """
    rows = Rows.of(rows)
    boxes = np.column_stack([rows.column(name) for name in ("x1", "y1", "x2", "y2")])
    kp = rows.column("kp") if "kp" in rows else None
    projected = CourtMap.of(homography).to_court(foot_points_px(boxes.astype(np.float64), kp))
    return projected[:, 0], projected[:, 1]


def in_play_area(x_m: float, y_m: float) -> bool:
    return PLAY_AREA[0] <= x_m <= PLAY_AREA[1] and PLAY_AREA[2] <= y_m <= PLAY_AREA[3]


@dataclass
class FilterResult:
    kept_rows: Rows
    hidden_track_nos: list[int]
    seated_track_nos: list[int] = field(default_factory=list)


def filter_tracks(
    rows: Rows | list[dict],
    *,
    homography: Court,
    fps: float,
    min_duration_s: float = 1.0,
    min_in_play_ratio: float = 0.7,
    force_keep: set[int] | None = None,
) -> FilterResult:
    """Keep tracks with ≥70 % of foot points in the play area and duration ≥ 1 s.

    Tracks that sit (pose) in ≥ 60 % of their judgeable frames are dropped: on a court
    players stand, on the bench and in the stands people sit.
    Referee tracks (median position outside the sidelines within ±2 m of the net) are
    excluded and reported as hidden. Tracks in ``force_keep`` (the owner restored, merged
    or numbered them) always stay.
    DE: Tracks mit ≥70 % Fußpunkten im Spielbereich und ≥1 s behalten; Schiedsrichter
    (Median außerhalb der Seitenlinien, ±2 m ums Netz) als versteckt melden. Tracks in
    ``force_keep`` (vom Besitzer bearbeitet) bleiben immer.
    """
    rows = Rows.of(rows)
    if not len(rows):
        return FilterResult(kept_rows=rows, hidden_track_nos=[])
    kept: list[int] = []
    hidden: list[int] = []
    seated: list[int] = []
    for track_no, track_rows in rows.groups("track_no").items():
        if force_keep and track_no in force_keep:
            kept.append(track_no)
            continue
        xs, ys = foot_points(track_rows, homography)
        in_play = (
            (xs >= PLAY_AREA[0])
            & (xs <= PLAY_AREA[1])
            & (ys >= PLAY_AREA[2])
            & (ys <= PLAY_AREA[3])
        )
        if in_play.mean() < min_in_play_ratio:
            continue
        # Duration from the time span, not the row count: with stride 2 a track has
        # half as many rows as frames, so counting rows halved every duration.
        # DE: Dauer aus der Zeitspanne, nicht aus der Zeilenzahl (bei Stride 2 halbiert).
        t_values = track_rows.column("t_s")
        duration_s = float(t_values.max() - t_values.min()) + 1.0 / fps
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
        kept.append(track_no)
    return FilterResult(
        kept_rows=rows.take(np.isin(rows.column("track_no"), kept)),
        hidden_track_nos=hidden,
        seated_track_nos=seated,
    )


def seated_share(rows: Rows | list[dict]) -> float:
    """Share of frames with a seated pose among frames where the pose can be judged.

    DE: Anteil sitzender Frames unter den Frames, in denen die Pose bewertbar ist.
    """
    rows = Rows.of(rows)
    votes = seated_votes(rows.column("kp")) if "kp" in rows else np.empty(0)
    return float(votes.mean()) if len(votes) else 0.0


def apply_edits(rows: Rows | list[dict], edits: list[dict]) -> Rows:
    """Apply an append-only edit log to raw track rows (see ``cv/edits.py``).

    Returns rows with a string ``track_id`` as well; deleted tracks are dropped. An undone
    edit is simply absent from the list. ``rows`` may already be renumbered (replaying the
    log twice changes nothing).
    DE: Das append-only Edit-Log auf die Track-Zeilen anwenden; gelöschte Tracks fallen weg.
    """
    state = replay(edits)
    rows = Rows.of(rows)
    if not len(rows):
        return rows
    rows = state.renumbered(rows)
    deleted = [no for no, hidden in state.hidden.items() if hidden]
    rows = rows.take(~np.isin(rows.column("track_no"), deleted))
    nos, index = np.unique(rows.column("track_no"), return_inverse=True)
    names = np.array([str(no) for no in nos.tolist()], dtype=object)
    return rows.with_columns(track_id=names[index] if len(names) else np.empty(0, dtype=object))


def _visible_in_polygon(x_m: float, y_m: float, polygon: np.ndarray) -> bool:
    if len(polygon) < 3:
        return False
    return cv2.pointPolygonTest(polygon.astype(np.float32), (float(x_m), float(y_m)), False) >= 0


def _visible_points(xs: np.ndarray, ys: np.ndarray, polygon: np.ndarray) -> np.ndarray:
    """``_visible_in_polygon`` for many points (DE: für viele Punkte)."""
    if len(polygon) < 3:
        return np.zeros(len(xs), dtype=bool)
    contour = polygon.astype(np.float32)
    test = cv2.pointPolygonTest
    points = zip(xs.tolist(), ys.tolist(), strict=True)
    return np.array([test(contour, point, False) >= 0 for point in points], dtype=bool)


def compute_positions(
    rows: Rows | list[dict],
    *,
    homography: Court,
    visible_polygon: np.ndarray,
    fps: float,
    camera_motion_segments: list | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> Rows:
    """Full position pass (SPEC §5.7): project → smooth and fill → speed → standing → visible.

    ``rows`` must already carry a ``track_id``. Gaps ≤ 0.5 s are filled by the smoother and marked
    ``interpolated``; longer gaps stay missing. Speed above the cap is kept but marked via
    ``speed_mps`` (stats exclude it).
    DE: Voller Positionslauf (SPEC §5.7).
    """
    rows = Rows.of(rows)
    max_gap_frames = max(1, int(round(INTERPOLATE_GAP_S * fps)))
    parts: list[Rows] = []
    tracks = rows.groups("track_id")
    for done, (track_id, track_rows) in enumerate(tracks.items()):
        if progress_callback is not None:
            progress_callback(done, len(tracks))
        track_rows = track_rows.sorted_by("frame_idx")
        frames = track_rows.column("frame_idx").astype(np.int64)
        measured = np.column_stack(foot_points(track_rows, homography))
        information = floor_information(
            homography,
            measured,
            track_rows.column("y2").astype(np.float64) - track_rows.column("y1"),
            ankles_seen(track_rows.column("kp") if "kp" in track_rows else None, len(frames)),
            fps=fps,
        )
        stretches: list[np.ndarray] = []
        breaks = np.flatnonzero(np.diff(frames) > max_gap_frames) + 1
        for seen in np.split(np.arange(len(frames)), breaks):
            for part in np.split(seen, jumps(measured[seen], fps=fps)):
                stretches.append(part)
        paths = []
        for part in stretches:
            full = np.arange(frames[part[0]], frames[part[-1]] + 1)
            path = smooth_path(
                frames[part] - full[0], measured[part], information[part], len(full), fps=fps
            )
            paths.append((part, full, path))
        for i, (part, full, path) in enumerate(paths):
            speed = np.append(np.hypot(*np.diff(path, axis=0).T) * fps, 0.0)
            if i + 1 < len(paths) and paths[i + 1][1][0] == full[-1] + 1:
                # A jump to another person: far above the speed cap, so no stats use it.
                # DE: Sprung zu einer anderen Person: weit über der Höchstgeschwindigkeit,
                # die Statistik lässt ihn aus.
                speed[-1] = float(np.hypot(*(paths[i + 1][2][0] - path[-1]))) * fps
            sigma_m = np.interp(full, frames[part], path_sigma_m(information[part], fps=fps))
            x_m, y_m = path[:, 0], path[:, 1]
            visible = _visible_points(x_m, y_m, visible_polygon)
            for segment in camera_motion_segments or []:
                visible &= ~((full >= segment.frame_start) & (full <= segment.frame_end))
            parts.append(
                Rows(
                    {
                        "frame_idx": full,
                        "t_s": full / fps,
                        "track_id": np.full(len(full), track_id, dtype=object),
                        "x_m": x_m,
                        "y_m": y_m,
                        "speed_mps": speed,
                        "visible": visible,
                        "interpolated": ~np.isin(full, frames[part]),
                        "estimated": np.zeros(len(full), dtype=bool),
                        "still": standing(path, sigma_m, fps=fps),
                    }
                )
            )
    return Rows.concat(parts, POSITIONS_SCHEMA.names)


def _end_velocity(rows: list[dict], fps: float, *, at_end: bool) -> np.ndarray:
    """Velocity (m/s) over the last/first ``ESTIMATE_VELOCITY_WINDOW_S`` of ``rows``.

    DE: Geschwindigkeit (m/s) über das letzte/erste Zeitfenster von ``rows``.
    """
    window = max(2, int(round(ESTIMATE_VELOCITY_WINDOW_S * fps)))
    part = rows[-window:] if at_end else rows[:window]
    if len(part) < 2:
        return np.zeros(2)
    dt = (int(part[-1]["frame_idx"]) - int(part[0]["frame_idx"])) / fps
    if dt <= 0:
        return np.zeros(2)
    v = np.array(
        [
            (float(part[-1]["x_m"]) - float(part[0]["x_m"])) / dt,
            (float(part[-1]["y_m"]) - float(part[0]["y_m"])) / dt,
        ]
    )
    speed = float(np.hypot(*v))
    if speed > ESTIMATE_MAX_SPEED_MPS:
        v *= ESTIMATE_MAX_SPEED_MPS / speed
    return v


def fill_identity_gaps(
    positions: Rows | list[dict],
    group_of: dict[str, str],
    *,
    fps: float,
    visible_polygon: np.ndarray,
    max_gap_s: float = ESTIMATE_GAP_S,
) -> list[dict]:
    """Estimate positions where one player was lost for up to ``max_gap_s``.

    ``group_of`` maps a track id to its player slot (tracks without a slot are their own
    group). Between the last sample before a gap and the first after it, a cubic Hermite
    curve keeps the speed and direction the player had at both ends (constant velocity
    that bends to where the player is found again), clamped to the play area. Returns only
    the new rows (``interpolated`` and ``estimated`` True, ``track_id`` of the track
    before the gap); the input is not modified. A player lost and never found again gets
    nothing: where he went is unknown.
    DE: Positionen schätzen, wo ein Spieler bis zu ``max_gap_s`` verloren war. Eine kubische
    Hermite-Kurve hält Tempo und Richtung an beiden Enden (konstante Geschwindigkeit, die
    zum Wiederfund-Punkt biegt), begrenzt auf den Spielbereich. Liefert nur neue Zeilen.
    """
    positions = Rows.of(positions)
    if not len(positions):
        return []
    group_rows: dict[str, list[np.ndarray]] = defaultdict(list)
    for track_id, numbers in (
        positions.with_columns(row_no=np.arange(len(positions))).groups("track_id").items()
    ):
        group_rows[group_of.get(track_id, f"track:{track_id}")].append(numbers.column("row_no"))

    max_gap_frames = int(round(max_gap_s * fps))
    out: list[dict] = []
    for numbers in group_rows.values():
        rows = positions.take(np.sort(np.concatenate(numbers))).sorted_by("frame_idx")
        # One sample per frame (tracks of one slot may overlap briefly).
        # DE: Ein Sample pro Frame (Tracks eines Slots können sich kurz überlappen).
        unique = rows.take(np.unique(rows.column("frame_idx"), return_index=True)[1])
        step = np.diff(unique.column("frame_idx").astype(np.int64))
        for k in np.flatnonzero((step > 1) & (step - 1 <= max_gap_frames)).tolist():
            around = list(unique[max(0, k - 60) : k + 61])
            split = min(k, 60)
            a, b = around[split], around[split + 1]
            fa, fb = int(a["frame_idx"]), int(b["frame_idx"])
            before = [r for r in around[: split + 1] if r["track_id"] == a["track_id"]]
            after = [r for r in around[split + 1 :] if r["track_id"] == b["track_id"]]
            p0 = np.array([float(a["x_m"]), float(a["y_m"])])
            p1 = np.array([float(b["x_m"]), float(b["y_m"])])
            v0 = _end_velocity(before, fps, at_end=True)
            v1 = _end_velocity(after, fps, at_end=False)
            duration = (fb - fa) / fps
            prev = p0
            for f in range(fa + 1, fb):
                s = (f - fa) / (fb - fa)
                h00 = 2 * s**3 - 3 * s**2 + 1
                h10 = s**3 - 2 * s**2 + s
                h01 = -2 * s**3 + 3 * s**2
                h11 = s**3 - s**2
                p = h00 * p0 + h10 * duration * v0 + h01 * p1 + h11 * duration * v1
                p = np.array(
                    [
                        min(max(p[0], PLAY_AREA[0]), PLAY_AREA[1]),
                        min(max(p[1], PLAY_AREA[2]), PLAY_AREA[3]),
                    ]
                )
                speed = float(np.hypot(*(p - prev))) * fps
                prev = p
                out.append(
                    {
                        "frame_idx": f,
                        "t_s": f / fps,
                        "track_id": a["track_id"],
                        "x_m": float(p[0]),
                        "y_m": float(p[1]),
                        "speed_mps": speed,
                        "visible": _visible_in_polygon(float(p[0]), float(p[1]), visible_polygon),
                        "interpolated": True,
                        "estimated": True,
                        "still": False,
                    }
                )
    return out


def estimated_boxes(
    estimates: list[dict], rows: Rows | list[dict], homography: Court
) -> list[dict]:
    """Pixel boxes for estimated positions: the last seen box and pose, moved along.

    The pose of a hidden player cannot be known, so the last detected box and keypoints
    of the track before the gap are moved to the estimated foot point and scaled by the
    perspective (size of one metre there vs. where last seen). ``rows`` are edited track
    rows with ``track_id``; output rows carry the same ``track_id``.
    DE: Pixelboxen für geschätzte Positionen: letzte gesehene Box und Pose, verschoben
    zum geschätzten Fußpunkt und perspektivisch skaliert (die Pose ist unbekannt).
    """
    if not estimates:
        return []
    court = CourtMap.of(homography)
    by_track = {
        track_id: track_rows.sorted_by("frame_idx")
        for track_id, track_rows in Rows.of(rows).groups("track_id").items()
    }
    frames_of = {tid: track_rows.column("frame_idx") for tid, track_rows in by_track.items()}

    bases: list[tuple[dict, dict]] = []
    last, base = None, {}
    for est in estimates:
        track_rows = by_track.get(est["track_id"])
        if track_rows is None:
            continue
        idx = int(np.searchsorted(frames_of[est["track_id"]], int(est["frame_idx"]))) - 1
        # The frames of one gap share the last box seen (DE: dieselbe letzte Box je Lücke).
        if (est["track_id"], idx) != last:
            last, base = (est["track_id"], idx), track_rows[max(idx, 0)]
        bases.append((est, base))
    if not bases:
        return []

    # All at once: a match has tens of thousands of them, and each projection has a fixed cost.
    # DE: Alle auf einmal: ein Spiel hat Zehntausende, und jede Projektion kostet Grundaufwand.
    def metre_px(places: np.ndarray) -> np.ndarray:
        half = np.array([0.5, 0.0])
        return np.hypot(*(court.to_image(places + half) - court.to_image(places - half)).T)

    feet = np.array([foot_point(base) for _, base in bases], dtype=np.float64)
    places = np.array([(est["x_m"], est["y_m"]) for est, _ in bases], dtype=np.float64)
    targets = court.to_image(places)
    ref, there = metre_px(court.to_court(feet)), metre_px(places)
    scales = np.clip(np.divide(there, ref, out=np.ones(len(ref)), where=ref > 0), 0.5, 2.0)

    out: list[dict] = []
    for (est, base), foot, target, scale in zip(bases, feet, targets, scales, strict=True):
        corners = np.array([[base["x1"], base["y1"]], [base["x2"], base["y2"]]], dtype=np.float64)
        (x1, y1), (x2, y2) = (target + (corners - foot) * scale).tolist()
        kp = None
        if base.get("kp") is not None:
            points = np.asarray(base["kp"], dtype=np.float32).reshape(-1, 3).copy()
            points[:, :2] = target + (points[:, :2].astype(np.float64) - foot) * scale
            kp = points.reshape(-1)
        out.append(
            {
                "frame_idx": int(est["frame_idx"]),
                "t_s": float(est["t_s"]),
                "track_id": est["track_id"],
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
                "kp": kp,
            }
        )
    return out


ESTIMATED_BOXES_SCHEMA = pa.schema(
    [
        ("frame_idx", pa.int32()),
        ("t_s", pa.float64()),
        ("track_no", pa.int32()),
        ("x1", pa.float32()),
        ("y1", pa.float32()),
        ("x2", pa.float32()),
        ("y2", pa.float32()),
        ("kp", pa.list_(pa.float32(), 51)),
    ]
)


def write_estimated_boxes(boxes: list[dict], path) -> None:
    """Write ``estimated_boxes.parquet`` (derived, rewritten by every postprocess run).

    DE: ``estimated_boxes.parquet`` schreiben (abgeleitet, jeder Lauf schreibt neu).
    """
    boxes = sorted(boxes, key=lambda box: box["frame_idx"])
    write_parquet(pa.Table.from_pylist(boxes, schema=ESTIMATED_BOXES_SCHEMA), path)


def read_estimated_boxes(path, *, from_s: float, to_s: float) -> list[dict]:
    """Estimated boxes in a time window ([] when the file does not exist yet)."""
    if not path.exists():
        return []
    return pq.read_table(path, filters=[("t_s", ">=", from_s), ("t_s", "<=", to_s)]).to_pylist()


def merge_estimated(rows: list[dict], estimated: list[dict]) -> list[dict]:
    """Add estimated boxes (``interpolated`` and ``estimated`` True) where a track has none.

    DE: Geschätzte Boxen ergänzen, wo der Track in dem Frame keine Box hat.
    """
    have = {(int(r["track_no"]), int(r["frame_idx"])) for r in rows}
    extra = [
        {**r, "conf": 0.0, "interpolated": True, "estimated": True}
        for r in estimated
        if (int(r["track_no"]), int(r["frame_idx"])) not in have
    ]
    return rows + extra


def write_positions(positions: Rows | list[dict], path) -> None:
    """Write positions to ``positions.parquet`` (SPEC §4.3), in frame order.

    The minimap reads a few seconds at a time; sorted, it only touches that part of the file.
    DE: In Frame-Reihenfolge: die Minimap liest wenige Sekunden und berührt nur diesen Teil.
    """
    rows = Rows.of(positions)
    columns = {}
    if len(rows):
        rows = rows.sorted_by("frame_idx")
        columns = {name: rows.column(name) for name in POSITIONS_SCHEMA.names if name in rows}
        for name in ("estimated", "still"):
            columns.setdefault(name, np.zeros(len(rows), dtype=bool))
    table = pa.table(
        {
            field.name: pa.array(columns.get(field.name, []), field.type, from_pandas=True)
            for field in POSITIONS_SCHEMA
        }
    )
    write_parquet(table, path)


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
