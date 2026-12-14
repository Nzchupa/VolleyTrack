"""Windowed overlay/positions, track list and thumbnails.

DE: Fenster-Overlay/Positionen, Track-Liste und Thumbnails.
"""

from __future__ import annotations

from collections import defaultdict

import cv2
import pyarrow.parquet as pq

from volleytrack.core.storage import Storage
from volleytrack.db.models import Video
from volleytrack.services.videos import proxy_key


def overlay(storage: Storage, video: Video, *, from_s: float, to_s: float) -> dict | None:
    """Pixel boxes for a time window (≤ 20 s), compact arrays (SPEC §6)."""
    path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    if not path.exists():
        return None
    rows = pq.read_table(path).to_pylist()
    frames: dict[int, list] = defaultdict(list)
    for row in rows:
        t = float(row["t_s"])
        if from_s <= t <= to_s:
            frames[int(row["frame_idx"])].append(
                [
                    str(row["track_no"]),
                    float(row["x1"]),
                    float(row["y1"]),
                    float(row["x2"]),
                    float(row["y2"]),
                ]
            )
    return {
        "fps": video.fps or 25.0,
        "frames": [[frame, frames[frame]] for frame in sorted(frames)],
        "tracks": {},
    }


def positions_window(storage: Storage, video: Video, *, from_s: float, to_s: float) -> dict | None:
    """Court-metre positions for a time window (for the minimap)."""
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
    return {
        "fps": video.fps or 25.0,
        "frames": [[frame, frames[frame]] for frame in sorted(frames)],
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


def track_thumb(
    storage: Storage, video: Video, *, track_no: int, frame_idx: int | None = None
) -> bytes | None:
    """Return a JPEG thumbnail of one tracked box cropped from the proxy frame."""
    proxy = storage.path_for(proxy_key(video))
    if not proxy.exists():
        return None
    track_path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    if not track_path.exists():
        return None

    rows = [r for r in pq.read_table(track_path).to_pylist() if int(r["track_no"]) == track_no]
    if not rows:
        return None
    if frame_idx is None:
        frame_idx = int(rows[len(rows) // 2]["frame_idx"])
    target = next((r for r in rows if int(r["frame_idx"]) == frame_idx), rows[len(rows) // 2])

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
    return encoded.tobytes()
