"""Export frames of your own video for labelling the ball, with pre-labels where known.

Usage (from backend/):
    uv run python ../scripts/ball-frames.py data/users/<user>/events/<event>/videos/<video> \
        /tmp/ball-dataset --count 400

Reads ``proxy.mp4`` (and ``ball_track.parquet`` if the ball pass ran) from the video folder,
picks ``--count`` frames spread over the video (read front to back, no seeking), and writes
a YOLO dataset: ``images/<name>.jpg``, ``labels/<name>.txt`` (one box per detected ball,
empty file otherwise) and ``data.yaml`` with the single class "ball". Import the folder into
CVAT or Roboflow as YOLO, fix and add boxes (also blurred balls), export as YOLO again and
train with ``scripts/train-ball.py`` (see docs/BALL.md). The frames stay on your computer.
DE: Frames eines eigenen Videos zum Labeln des Balls exportieren, mit Vor-Labels aus dem
Ball-Durchlauf. Ergebnis ist ein YOLO-Datensatz für CVAT/Roboflow und train-ball.py.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import pyarrow.parquet as pq


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("video_dir", type=Path, help="video folder with proxy.mp4")
    parser.add_argument("out_dir", type=Path, help="output dataset folder")
    parser.add_argument("--count", type=int, default=400, help="frames to export")
    parser.add_argument("--box-px", type=float, default=20.0, help="pre-label box size (px)")
    parser.add_argument("--prefix", default="", help="file name prefix (several videos)")
    args = parser.parse_args()

    proxy = args.video_dir / "proxy.mp4"
    cap = cv2.VideoCapture(str(proxy))
    if not cap.isOpened():
        raise SystemExit(f"cannot open {proxy}")
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    if total <= 0:
        raise SystemExit("the video reports no frames")

    # Detected (not interpolated) ball centres by frame: they become pre-labels.
    # DE: Erkannte (nicht interpolierte) Ballmitten je Frame werden zu Vor-Labels.
    ball: dict[int, tuple[float, float]] = {}
    track_path = args.video_dir / "ball_track.parquet"
    if track_path.exists():
        for row in pq.read_table(track_path).to_pylist():
            if not row["interpolated"]:
                ball[int(row["frame_idx"])] = (float(row["x_px"]), float(row["y_px"]))

    step = max(1, total // max(1, args.count))
    wanted = set(range(0, total, step))
    images = args.out_dir / "images"
    labels = args.out_dir / "labels"
    images.mkdir(parents=True, exist_ok=True)
    labels.mkdir(parents=True, exist_ok=True)

    written = labelled = 0
    frame_idx = 0
    while frame_idx < total and cap.grab():
        if frame_idx in wanted:
            ok, frame = cap.retrieve()
            if ok:
                h, w = frame.shape[:2]
                name = f"{args.prefix}{frame_idx:07d}"
                cv2.imwrite(str(images / f"{name}.jpg"), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
                lines = []
                if frame_idx in ball:
                    x, y = ball[frame_idx]
                    lines.append(
                        f"0 {x / w:.6f} {y / h:.6f} {args.box_px / w:.6f} {args.box_px / h:.6f}"
                    )
                    labelled += 1
                (labels / f"{name}.txt").write_text("\n".join(lines))
                written += 1
        frame_idx += 1
    cap.release()

    (args.out_dir / "data.yaml").write_text(
        f"path: {args.out_dir.resolve()}\ntrain: images\nval: images\nnames:\n  0: ball\n"
    )
    print(f"{written} frames written to {args.out_dir}, {labelled} with a pre-labelled ball")


if __name__ == "__main__":
    main()
