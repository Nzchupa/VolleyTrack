"""The part of a cloud pass that runs inside the Modal container.

Pure: takes a spec and a root folder (the mounted Volume), runs the same resumable
``detect_video`` loop as the local worker and returns its summary. It has no Modal
imports, so tests run it locally with fake detectors.
DE: Der Teil eines Cloud-Durchlaufs, der im Modal-Container läuft. Rein: Spec und
Wurzelordner rein, derselbe fortsetzbare ``detect_video``-Lauf wie lokal, Zusammenfassung
raus. Keine Modal-Imports, daher lokal mit Fake-Detektoren testbar.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from volleytrack.cv.ball import ball_batch_size
from volleytrack.cv.detect import CropDetector, Detector, detect_video

DetectorFactory = Callable[[str, str, int, int | None], Detector]
"""(kind, model path, imgsz, class_id) → detector. DE: Erzeugt einen Detektor."""


def _ultralytics_detector(kind: str, model: str, imgsz: int, class_id: int | None) -> Detector:
    if kind == "ball":
        from volleytrack.cv.ball import make_ball_detector

        return make_ball_detector(model, imgsz, class_id)
    from volleytrack.cv.detect import UltralyticsDetector

    return UltralyticsDetector(model_name=model, imgsz=imgsz)


def resolve_model(model: str, root: Path) -> str:
    """Own weights are uploaded under ``weights/``; stock names are downloaded by ultralytics.

    DE: Eigene Gewichte liegen unter ``weights/``; Standardnamen lädt ultralytics selbst.
    """
    return str(root / model) if model.startswith("weights/") else model


def run_pass(
    spec: dict[str, Any],
    root: Path,
    *,
    progress: Callable[[int, int], None] | None = None,
    make_detector: DetectorFactory = _ultralytics_detector,
) -> dict[str, Any]:
    """Run one detection pass described by ``spec`` on files below ``root``.

    The output folder keeps the checkpoint, so a new call after a crash or a cancel
    continues from the last complete chunk.
    DE: Einen Erkennungslauf nach ``spec`` ausführen. Der Ausgabeordner behält den
    Checkpoint, daher setzt ein neuer Aufruf nach Absturz oder Abbruch fort.
    """
    kind = spec["kind"]
    model = resolve_model(spec["model"], root)
    detector = make_detector(kind, model, int(spec["imgsz"]), spec.get("class_id"))
    crop = spec.get("crop")
    if kind == "person" and crop:
        detector = CropDetector(
            detector,
            make_detector(kind, model, int(spec["crop_imgsz"]), spec.get("class_id")),
            (int(crop[0]), int(crop[1]), int(crop[2]), int(crop[3])),
        )
    summary = detect_video(
        root / spec["video"],
        root / spec["out_dir"],
        detector,
        stride=int(spec.get("stride", 1)),
        batch_size=ball_batch_size(model) if kind == "ball" else 8,
        preset=spec["preset"],
        model=spec["model_label"],
        progress_callback=progress,
    )
    return {
        "frames_processed": summary.frames_processed,
        "total_frames": summary.total_frames,
        "detections": summary.detections,
        "elapsed_s": summary.elapsed_s,
        "frames_resumed": summary.frames_resumed,
    }
