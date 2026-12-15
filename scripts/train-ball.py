"""Fine-tune a YOLO ball detector on a volleyball dataset (runs on the owner's GPU).

Usage (from backend/):
    uv run python ../scripts/train-ball.py path/to/data.yaml --model yolo11s.pt --epochs 80

``data.yaml`` is a YOLO-format dataset with one class (the ball), e.g. exported from
Roboflow Universe in "YOLOv11" format, or frames from your own videos labelled there.
Check the dataset licence before training (CC BY 4.0 is fine, NC/ND is not for AGPL).
The best weights end up in runs/ball/<name>/weights/best.pt; copy them to
data/models/ball.pt and set BALL_MODEL=data/models/ball.pt in .env.
DE: Feintuning eines YOLO-Balldetektors auf einem Volleyball-Datensatz (lokale GPU).
"""

from __future__ import annotations

import argparse


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data", help="YOLO data.yaml with a single ball class")
    parser.add_argument("--model", default="yolo11s.pt", help="start weights")
    parser.add_argument("--epochs", type=int, default=80)
    # Small objects: keep the large input size; batch 8 fits into 6 GB at 1280.
    # DE: Kleine Objekte: große Eingabe behalten; Batch 8 passt bei 1280 in 6 GB.
    parser.add_argument("--imgsz", type=int, default=1280)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--name", default="ball")
    args = parser.parse_args()

    from ultralytics import YOLO

    model = YOLO(args.model)
    model.train(
        data=args.data,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        project="runs/ball",
        name=args.name,
        # Motion blur and lighting vary a lot between halls; mosaic helps tiny objects.
        # DE: Bewegungsunschärfe und Licht variieren stark; Mosaic hilft kleinen Objekten.
        mosaic=1.0,
        degrees=0.0,
        fliplr=0.5,
        patience=20,
    )


if __name__ == "__main__":
    main()
