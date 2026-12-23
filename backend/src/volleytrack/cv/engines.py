"""TensorRT engines: the same YOLO weights compiled for this GPU (D41).

An engine is built once per model, input shape and batch size, checked against the original
weights on a photo and kept in ``DATA_DIR/models/engines``. Whatever goes wrong, the caller
gets the plain PyTorch detector instead: slower, but the job runs.
DE: TensorRT-Engines: dieselben YOLO-Gewichte, für diese GPU kompiliert. Einmal je Modell,
Eingabegröße und Batch gebaut und mit den Originalgewichten verglichen. Bei jedem Problem
bekommt der Aufrufer den normalen PyTorch-Detektor.
"""

from __future__ import annotations

import hashlib
import logging
import math
import shutil
from collections.abc import Callable
from importlib.metadata import PackageNotFoundError, version
from importlib.util import find_spec
from pathlib import Path

import numpy as np

from volleytrack.cv.detect import Detections, Detector

logger = logging.getLogger("volleytrack.cv")

# (model name or engine file, input size) → detector
# DE: (Modellname oder Engine-Datei, Eingabegröße) → Detektor
DetectorMaker = Callable[[str, "int | list[int]"], Detector]


def missing_packages() -> list[str]:
    """What TensorRT needs and is not installed (`scripts/setup-tensorrt.sh`)."""
    missing = [name for name in ("tensorrt", "onnx") if find_spec(name) is None]
    if "tensorrt" not in missing and _tensorrt_version().split(".")[0] != "10":
        # 11 takes half precision only through NVIDIA ModelOpt, another large package.
        # DE: 11 kann halbe Genauigkeit nur über NVIDIA ModelOpt, noch ein großes Paket.
        missing.append("tensorrt 10")
    return missing


def _tensorrt_version() -> str:
    for name in ("tensorrt-cu12", "tensorrt"):
        try:
            return version(name)
        except PackageNotFoundError:
            continue
    return "0"


def input_shape(width: int, height: int, imgsz: int, multiple: int = 32) -> list[int]:
    """Network input ``[height, width]`` for a picture scaled to ``imgsz`` on its long side.

    An engine has one fixed shape. With ``multiple`` 32 it is the one PyTorch uses for this
    picture; a larger one lets crops of similar size share an engine (the rest is padding).
    DE: Netzeingabe ``[Höhe, Breite]``. Mit ``multiple`` 32 wie bei PyTorch; ein größerer
    Wert lässt ähnlich große Ausschnitte eine Engine teilen.
    """
    scale = imgsz / max(width, height)
    return [math.ceil(round(side * scale) / multiple) * multiple for side in (height, width)]


class FixedBatchDetector:
    """Feeds an engine exactly ``batch`` frames, repeating the last one if there are fewer.

    DE: Gibt einer Engine immer genau ``batch`` Frames, notfalls den letzten mehrfach.
    """

    def __init__(self, inner: Detector, batch: int) -> None:
        self._inner = inner
        self._batch = batch

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        out: list[Detections] = []
        for k in range(0, len(frames), self._batch):
            chunk = frames[k : k + self._batch]
            padded = chunk + [chunk[-1]] * (self._batch - len(chunk))
            out.extend(self._inner.detect(padded)[: len(chunk)])
        return out


def accelerated(
    make: DetectorMaker,
    model_name: str,
    *,
    picture_size: tuple[int, int],
    imgsz: int,
    batch: int,
    engines_dir: Path | None,
    multiple: int = 32,
    on_build: Callable[[], None] | None = None,
    build: Callable[..., Path] | None = None,
) -> tuple[Detector, bool]:
    """Detector on a TensorRT engine, or on PyTorch if that fails → (detector, is_engine).

    ``picture_size`` is (width, height) of the frames it will get; ``on_build`` is called
    before a new engine is built, which takes minutes.
    DE: Detektor auf einer TensorRT-Engine, sonst auf PyTorch → (Detektor, ist_engine).
    ``on_build`` wird vor einem neuen, minutenlangen Bau aufgerufen.
    """
    missing = missing_packages() if engines_dir is not None and build is None else []
    if engines_dir is None or missing:
        if missing:
            logger.info("TensorRT not used, missing: %s", ", ".join(missing))
        return make(model_name, imgsz), False
    width, height = picture_size
    shape = input_shape(width, height, imgsz, multiple)
    engine: Path | None = None
    try:
        engine = (build or ensure_engine)(
            make, model_name, shape=shape, batch=batch, engines_dir=engines_dir, on_build=on_build
        )
        detector = FixedBatchDetector(make(str(engine), shape), batch)
        # The first call loads the engine and takes its memory: fail here, not mid-video.
        # DE: Der erste Aufruf lädt die Engine und belegt Speicher: hier scheitern, nicht
        # mitten im Video.
        detector.detect([np.zeros((height, width, 3), dtype=np.uint8)])
        return detector, True
    except Exception as exc:  # noqa: BLE001 - every failure has the same answer: PyTorch
        logger.warning("TensorRT failed for %s, using PyTorch", model_name, exc_info=True)
        if engine is not None and "memory" not in str(exc).lower():
            engine.unlink(missing_ok=True)  # a broken file: build it anew next time
    _free_gpu_memory()
    return make(model_name, imgsz), False


def ensure_engine(
    make: DetectorMaker,
    model_name: str,
    *,
    shape: list[int],
    batch: int,
    engines_dir: Path,
    on_build: Callable[[], None] | None = None,
) -> Path:  # pragma: no cover - needs an NVIDIA GPU
    """Path of the engine for these weights and shape, building and checking it if needed.

    DE: Pfad der Engine für diese Gewichte und Größe; baut und prüft sie bei Bedarf.
    """
    import torch
    from ultralytics import YOLO

    model = YOLO(model_name)  # downloads stock weights on first use
    weights = Path(str(model.ckpt_path))
    digest = hashlib.sha256(weights.read_bytes()).hexdigest()[:8]
    gpu = "".join(c if c.isalnum() else "-" for c in torch.cuda.get_device_name(0))
    name = f"{weights.stem}-{digest}-{shape[1]}x{shape[0]}-b{batch}-trt{_tensorrt_version()}-{gpu}"
    final = engines_dir / f"{name}.engine"
    if final.exists():
        return final
    if on_build is not None:
        on_build()
    # Built next to a copy of the weights: ultralytics names the output after them.
    # DE: Neben einer Kopie der Gewichte gebaut: ultralytics benennt die Ausgabe danach.
    work = engines_dir / f"{name}.tmp"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        copy = work / "model.pt"
        shutil.copy(weights, copy)
        built = YOLO(str(copy)).export(
            format="engine",
            imgsz=shape,
            batch=batch,
            quantize=16,
            simplify=False,  # TensorRT optimises the graph itself; saves the onnxruntime package
            device=0,
        )
        check_engine(
            make(model_name, max(shape)), FixedBatchDetector(make(str(built), shape), batch)
        )
        Path(str(built)).replace(final)
    finally:
        shutil.rmtree(work, ignore_errors=True)
        _free_gpu_memory()
    return final


def check_engine(
    original: Detector, engine: Detector, photo: np.ndarray | None = None, min_conf: float = 0.4
) -> None:
    """Raise if the engine does not find what the original weights find on a photo.

    Half precision can go wrong silently (no boxes at all), which would show only after hours.
    DE: Fehler, wenn die Engine auf einem Foto nicht dasselbe findet wie die Originalgewichte.
    Halbe Genauigkeit kann still scheitern (gar keine Boxen).
    """
    if photo is None:
        import cv2
        from ultralytics.utils import ASSETS

        photo = cv2.imread(str(ASSETS / "bus.jpg"))
    expected, found = (
        det.boxes[det.boxes[:, 4] >= min_conf]
        for det in (original.detect([photo])[0], engine.detect([photo])[0])
    )
    if abs(len(expected) - len(found)) > 1:
        raise RuntimeError(f"engine finds {len(found)} objects instead of {len(expected)}")


def _free_gpu_memory() -> None:
    import gc

    gc.collect()
    if find_spec("torch") is None:
        return
    import torch

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
