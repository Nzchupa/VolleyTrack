#!/usr/bin/env python3
"""Verify the CUDA/PyTorch toolchain and run a tiny YOLO inference.

Prints PyTorch/CUDA info, then runs YOLO nano on a blank 640x640 frame on the
GPU. Weights are downloaded once into ``<repo>/data/models`` (gitignored).
A blank frame is expected to produce 0 detections — it only proves the forward
pass runs on the GPU.

Run from the backend dir so the venv is used:
    cd backend && uv sync --extra gpu && uv run python ../scripts/check-gpu.py

DE: Prüft die CUDA/PyTorch-Toolchain und führt eine kleine YOLO-Inferenz aus.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import torch
from ultralytics import YOLO

REPO_ROOT = Path(__file__).resolve().parents[1]
MODELS_DIR = REPO_ROOT / "data" / "models"
MODEL_NAME = "yolo11n.pt"


def main() -> int:
    print(f"torch {torch.__version__} (CUDA runtime {torch.version.cuda})")

    if not torch.cuda.is_available():
        print("CUDA is NOT available.", file=sys.stderr)
        print("Check the Windows NVIDIA driver, then:", file=sys.stderr)
        print("  cd backend && uv sync --extra gpu", file=sys.stderr)
        return 1

    print("CUDA available: yes")
    print(f"device: {torch.cuda.get_device_name(0)}")

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    model_path = MODELS_DIR / MODEL_NAME
    model = YOLO(str(model_path))  # downloads MODEL_NAME on first run

    frame = np.zeros((640, 640, 3), dtype=np.uint8)
    start = time.perf_counter()
    results = model.predict(frame, imgsz=640, device="cuda:0", verbose=False)
    elapsed_ms = (time.perf_counter() - start) * 1000.0

    num_detections = len(results[0].boxes)
    print(f"YOLO inference: {num_detections} detections in {elapsed_ms:.1f} ms")
    print("(blank frame -> 0 detections expected; non-zero output means the GPU pass worked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
