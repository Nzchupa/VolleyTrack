"""Dev-only annotated render of tracks over a video.

Draws tracked boxes and track IDs onto each frame and writes an MP4 so tracking
quality can be eyeballed. Not a product feature (CLAUDE.md §3, ROADMAP M1b).
DE: Nur für die Entwicklung gedachte, annotierte Darstellung der Tracks über dem Video.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import pyarrow.parquet as pq


def _load_tracks(tracks_path: Path) -> dict[int, list[tuple[int, float, float, float, float]]]:
    table = pq.read_table(tracks_path)
    if table.num_rows == 0:
        return {}
    frame_idx = table.column("frame_idx").to_numpy()
    track_no = table.column("track_no").to_numpy()
    x1 = table.column("x1").to_numpy()
    y1 = table.column("y1").to_numpy()
    x2 = table.column("x2").to_numpy()
    y2 = table.column("y2").to_numpy()

    by_frame: dict[int, list[tuple[int, float, float, float, float]]] = {}
    for i in range(len(frame_idx)):
        by_frame.setdefault(int(frame_idx[i]), []).append(
            (int(track_no[i]), float(x1[i]), float(y1[i]), float(x2[i]), float(y2[i]))
        )
    return by_frame


def debug_render(src: Path, tracks_path: Path, dst: Path, *, labels: bool = True) -> Path:
    """Draw tracked boxes + IDs over ``src`` and write an annotated MP4 to ``dst``."""
    tracks_by_frame = _load_tracks(tracks_path)

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise ValueError(f"could not open video {src}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    dst.parent.mkdir(parents=True, exist_ok=True)

    writer = None
    for fourcc_name in ("avc1", "mp4v"):
        writer = cv2.VideoWriter(
            str(dst), cv2.VideoWriter_fourcc(*fourcc_name), fps, (width, height)
        )
        if writer.isOpened():
            break
    if writer is None or not writer.isOpened():
        raise RuntimeError("could not open a VideoWriter for the annotated render")

    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        for track_no, bx1, by1, bx2, by2 in tracks_by_frame.get(idx, []):
            cv2.rectangle(frame, (int(bx1), int(by1)), (int(bx2), int(by2)), (0, 255, 0), 2)
            if labels:
                cv2.putText(
                    frame,
                    str(track_no),
                    (int(bx1), int(by1) - 4),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 0),
                    2,
                )
        writer.write(frame)
        idx += 1

    cap.release()
    writer.release()
    return dst
