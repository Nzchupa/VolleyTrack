"""Windowed overlay/positions, track list and thumbnails.

DE: Fenster-Overlay/Positionen, Track-Liste und Thumbnails.
"""

from __future__ import annotations

import threading
from collections import defaultdict

import cv2
import pyarrow.parquet as pq

from volleytrack.core.storage import Storage
from volleytrack.cv.keypoints import compact as compact_keypoints
from volleytrack.cv.postprocess import fill_box_gaps, merge_estimated, read_estimated_boxes
from volleytrack.db.models import Video
from volleytrack.services.identities import resolve_track_no
from volleytrack.services.videos import proxy_key

# Boxes missing for up to this long inside one track are interpolated for display.
# DE: Bis zu dieser Dauer fehlende Boxen eines Tracks werden für die Anzeige interpoliert.
OVERLAY_MAX_GAP_S = 1.0


def overlay(
    storage: Storage,
    video: Video,
    *,
    from_s: float,
    to_s: float,
    keypoints: bool = False,
    track_info: dict[int, dict] | None = None,
    all_people: bool = False,
) -> dict | None:
    """Pixel boxes for a time window (≤ 20 s), compact arrays (SPEC §6).

    Each box is ``[track_id, x1, y1, x2, y2, interpolated]`` (0 seen, 1 filled short
    gap, 2 estimated: player hidden for longer, last pose moved along) plus, with ``keypoints``, a
    7th element: 34 ints ``[x0, y0, …]`` (-1 = not visible) or null. Short gaps in a track
    are filled on read (``interpolated`` = 1) so boxes do not flicker when the detector
    misses a player for a few frames. The window is read with a margin so gaps that
    cross its edges are filled too. ``tracks`` maps each track id in the window to its
    display info (label = number, else slot, else raw number). Unless ``all_people``,
    tracks that ``track_info`` marks as not a player (off the court) are left out.
    DE: Kurze Lücken eines Tracks werden beim Lesen gefüllt (``interpolated`` = 1),
    damit Boxen nicht flackern; das Fenster wird mit Rand gelesen.
    """
    path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    if not path.exists():
        return None
    fps = video.fps or 25.0
    table = pq.read_table(
        path,
        filters=[
            ("t_s", ">=", from_s - OVERLAY_MAX_GAP_S),
            ("t_s", "<=", to_s + OVERLAY_MAX_GAP_S),
        ],
    )
    info = track_info or {}
    rows = table.to_pylist()
    if not all_people:
        rows = [r for r in rows if is_player(info, int(r["track_no"]))]
    rows = fill_box_gaps(rows, max_gap_frames=max(1, round(OVERLAY_MAX_GAP_S * fps)))
    # Longer gaps of one player: last seen box and pose moved along the estimated path.
    # DE: Längere Lücken: letzte Box und Pose entlang des geschätzten Wegs verschoben.
    estimated = read_estimated_boxes(
        storage.path_for(f"{video.storage_dir}/estimated_boxes.parquet"), from_s=from_s, to_s=to_s
    )
    if not all_people:
        estimated = [r for r in estimated if is_player(info, int(r["track_no"]))]
    rows = merge_estimated(rows, estimated)
    frames: dict[int, list] = defaultdict(list)
    seen: set[int] = set()
    for row in rows:
        t = float(row["t_s"])
        if from_s <= t <= to_s:
            box = [
                str(row["track_no"]),
                float(row["x1"]),
                float(row["y1"]),
                float(row["x2"]),
                float(row["y2"]),
                2 if row.get("estimated") else 1 if row["interpolated"] else 0,
            ]
            if keypoints:
                box.append(compact_keypoints(row.get("kp")))
            frames[int(row["frame_idx"])].append(box)
            seen.add(int(row["track_no"]))
    return {
        "fps": fps,
        "frames": [[frame, frames[frame]] for frame in sorted(frames)],
        "tracks": {str(no): info.get(no, {"label": f"#{no}"}) for no in sorted(seen)},
        "ball": ball_window(storage, video, from_s=from_s, to_s=to_s),
    }


def is_player(track_info: dict[int, dict], track_no: int) -> bool:
    """True unless the track is known and marked as off the court (see ``track_info``).

    DE: True, außer der Track ist bekannt und als außerhalb des Feldes markiert.
    """
    return bool(track_info.get(track_no, {}).get("player", True))


def ball_window(storage: Storage, video: Video, *, from_s: float, to_s: float) -> list[list]:
    """Ball points ``[frame_idx, x_px, y_px, interpolated]`` for a window ([] if none).

    DE: Ballpunkte für ein Zeitfenster ([] wenn kein Ball-Durchlauf).
    """
    path = storage.path_for(f"{video.storage_dir}/ball_track.parquet")
    if not path.exists():
        return []
    table = pq.read_table(path, filters=[("t_s", ">=", from_s), ("t_s", "<=", to_s)])
    return [
        [
            int(r["frame_idx"]),
            round(float(r["x_px"]), 1),
            round(float(r["y_px"]), 1),
            1 if r["interpolated"] else 0,
        ]
        for r in table.to_pylist()
    ]


def positions_window(
    storage: Storage,
    video: Video,
    *,
    from_s: float,
    to_s: float,
    track_info: dict[int, dict] | None = None,
    edits: list[dict] | None = None,
    all_people: bool = False,
) -> dict | None:
    """Court-metre positions for a time window (for the minimap).

    Unless ``all_people``, tracks marked as not a player are left out (as in ``overlay``).
    DE: Ohne ``all_people`` fehlen Tracks, die nicht als Spieler gelten (wie ``overlay``).
    """
    path = storage.path_for(f"{video.storage_dir}/positions.parquet")
    if not path.exists():
        return None
    rows = pq.read_table(path).to_pylist()
    frames: dict[int, list] = defaultdict(list)
    for row in rows:
        t = float(row["t_s"])
        if from_s <= t <= to_s:
            frames[int(row["frame_idx"])].append(
                [row["track_id"], float(row["x_m"]), float(row["y_m"])]
            )
    # Display info per positions track id (merged "m3" and split "12a" resolve to the
    # raw track behind them), so the minimap can label and assign circles.
    # DE: Anzeige-Infos je Positions-Track-ID (für Beschriftung und Zuordnung im Minimap).
    info = track_info or {}
    tracks: dict[str, dict] = {}
    for frame_rows in frames.values():
        for track_id, _x, _y in frame_rows:
            if track_id in tracks:
                continue
            no = resolve_track_no(track_id, edits or [])
            tracks[track_id] = {
                "track_no": no,
                **(info.get(no, {}) if no is not None else {}),
            }
            tracks[track_id].setdefault("label", f"#{track_id}")
    if not all_people:
        off = {tid for tid, meta in tracks.items() if meta.get("player") is False}
        if off:
            for frame in list(frames):
                frames[frame] = [r for r in frames[frame] if r[0] not in off]
            tracks = {tid: meta for tid, meta in tracks.items() if tid not in off}
    return {
        "fps": video.fps or 25.0,
        "frames": [[frame, frames[frame]] for frame in sorted(frames)],
        "tracks": tracks,
    }


def list_tracks(storage: Storage, video: Video) -> list[dict]:
    """Raw track list (track_no + frame range + duration) from tracks_raw.parquet."""
    path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    if not path.exists():
        return []
    rows = pq.read_table(path).to_pylist()
    by_track: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        by_track[int(row["track_no"])].append(row)

    fps = video.fps or 25.0
    tracks = []
    for track_no, track_rows in sorted(by_track.items()):
        frames = [int(r["frame_idx"]) for r in track_rows]
        tracks.append(
            {
                "track_no": track_no,
                "frame_from": min(frames),
                "frame_to": max(frames),
                "duration_s": (max(frames) - min(frames) + 1) / fps,
            }
        )
    return tracks


# The editor asks for one thumbnail per track (often 150+ at once). Each decode seeks the
# proxy; without a limit they filled the API thread pool and every other request waited.
# DE: Der Editor fragt je Track ein Vorschaubild an (oft 150+ gleichzeitig). Ohne Grenze
# füllten die Decodes den Thread-Pool der API und alle anderen Anfragen warteten.
_THUMB_DECODES = threading.BoundedSemaphore(2)


def track_thumb(
    storage: Storage, video: Video, *, track_no: int, frame_idx: int | None = None
) -> bytes | None:
    """Return a JPEG thumbnail of one tracked box cropped from the proxy frame.

    Thumbnails are cached on disk next to the derived data; raw files stay untouched.
    DE: Vorschaubilder werden neben den abgeleiteten Daten zwischengespeichert.
    """
    proxy = storage.path_for(proxy_key(video))
    if not proxy.exists():
        return None
    track_path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    if not track_path.exists():
        return None

    stamp = track_path.stat().st_mtime_ns
    cache = storage.path_for(
        f"{video.storage_dir}/thumbs/{track_no}_{frame_idx if frame_idx is not None else 'm'}_"
        f"{stamp}.jpg"
    )
    if cache.exists():
        return cache.read_bytes()

    # Read only this track's rows instead of the whole table.
    # DE: Nur die Zeilen dieses Tracks lesen statt der ganzen Tabelle.
    rows = pq.read_table(track_path, filters=[("track_no", "=", track_no)]).to_pylist()
    if not rows:
        return None
    if frame_idx is None:
        frame_idx = int(rows[len(rows) // 2]["frame_idx"])
    target = next((r for r in rows if int(r["frame_idx"]) == frame_idx), rows[len(rows) // 2])

    with _THUMB_DECODES:
        cap = cv2.VideoCapture(str(proxy))
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(target["frame_idx"]))
        ok, frame = cap.read()
        cap.release()
    if not ok:
        return None

    x1, y1 = int(target["x1"]), int(target["y1"])
    x2, y2 = int(target["x2"]), int(target["y2"])
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(frame.shape[1], x2), min(frame.shape[0], y2)
    if x2 <= x1 or y2 <= y1:
        return None
    crop = frame[y1:y2, x1:x2]
    ok, encoded = cv2.imencode(".jpg", crop)
    if not ok:
        return None
    data = encoded.tobytes()
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(cache)
    except OSError:
        pass  # a missing cache only costs speed / DE: fehlender Cache kostet nur Zeit
    return data
