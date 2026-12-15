"""Detection: Detector protocol, presets, and the resumable detection pass.

The detection pass reads frames with PyAV in a background thread, batches them into
the detector, and writes chunked Parquet parts plus a checkpoint so a restarted job
continues from the last complete chunk (SPEC §5.4). Raw detections are immutable.
DE: Erkennung: Detector-Protokoll, Presets und der wiederaufnehmbare Erkennungslauf.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from queue import Full, Queue
from typing import Protocol

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

_SCHEMA = pa.schema(
    [
        ("frame_idx", pa.int32()),
        ("t_s", pa.float64()),
        ("x1", pa.float32()),
        ("y1", pa.float32()),
        ("x2", pa.float32()),
        ("y2", pa.float32()),
        ("conf", pa.float32()),
    ]
)


@dataclass
class Detections:
    """Detections for one frame.

    ``boxes`` is an (N, 5) float32 array of ``[x1, y1, x2, y2, conf]`` in proxy pixel
    coordinates, person class only.
    DE: Erkennungen eines Frames in Proxy-Pixelkoordinaten (nur Person-Klasse).
    """

    boxes: np.ndarray


class Detector(Protocol):
    """Runs person detection on a batch of frames.

    DE: Führt Personenerkennung auf einem Batch von Frames aus.
    """

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        """Return one ``Detections`` per input frame, in the same order."""
        ...


@dataclass(frozen=True)
class DetectionPreset:
    model: str
    imgsz: int
    stride: int  # process every N-th frame


# YOLO11 is the stable detection family shipped with the installed ultralytics.
PRESETS: dict[str, DetectionPreset] = {
    "fast": DetectionPreset(model="yolo11n.pt", imgsz=960, stride=2),
    "balanced": DetectionPreset(model="yolo11s.pt", imgsz=1280, stride=1),
    "accurate": DetectionPreset(model="yolo11m.pt", imgsz=1280, stride=1),
}
DEFAULT_PRESET = "balanced"


class FakeDetector:
    """Deterministic detector for tests — returns the same fixed person box per frame."""

    def __init__(
        self, box: tuple[float, float, float, float, float] = (10, 10, 60, 110, 0.9)
    ) -> None:
        self._box = np.asarray(box, dtype=np.float32)

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        return [Detections(boxes=self._box.reshape(1, 5).copy()) for _ in frames]


class UltralyticsDetector:
    """YOLO detector backed by ultralytics (person class only).

    ultralytics/torch are imported lazily so this module imports without the ``gpu`` extra.
    DE: ultralytics/torch werden lazy importiert, damit dieses Modul ohne das ``gpu``-Extra lädt.
    """

    def __init__(
        self,
        model_name: str = "yolo11s.pt",
        imgsz: int = 1280,
        conf: float = 0.25,
        device: str = "cuda:0",
        half: bool = True,
    ) -> None:
        try:
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover - needs the gpu extra
            raise RuntimeError(
                "ultralytics is required for real detection; run `uv sync --extra gpu`"
            ) from exc
        self._model = YOLO(model_name)
        self._imgsz = imgsz
        self._conf = conf
        self._device = device
        self._half = half

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        # classes=[0] keeps the person class only. `half=True` maps to the FP16
        # `quantize=16` scheme (the deprecated `half` flag was removed upstream).
        results = self._model.predict(
            frames,
            imgsz=self._imgsz,
            conf=self._conf,
            device=self._device,
            quantize=16 if self._half else None,
            classes=[0],
            verbose=False,
        )
        out: list[Detections] = []
        for result in results:
            boxes = result.boxes
            if boxes is None or len(boxes) == 0:
                out.append(Detections(boxes=np.empty((0, 5), dtype=np.float32)))
                continue
            xyxy = boxes.xyxy.detach().cpu().numpy().astype(np.float32)
            confs = boxes.conf.detach().cpu().numpy().astype(np.float32)[:, None]
            out.append(Detections(boxes=np.concatenate([xyxy, confs], axis=1)))
        return out


@dataclass
class DetectionSummary:
    """Result of a detection pass.

    DE: Ergebnis eines Erkennungslaufs.
    """

    frames_processed: int
    total_frames: int
    detections: int
    elapsed_s: float

    @property
    def processing_fps(self) -> float:
        return self.frames_processed / self.elapsed_s if self.elapsed_s > 0 else 0.0


def _read_frames(
    container: av.container.InputContainer,
    queue: Queue,
    stride: int,
    start_frame: int,
    fallback_fps: float,
    stop_event: threading.Event,
) -> None:
    """Decode frames in presentation order and push (frame_idx, t_s, array) into the queue."""
    try:
        for idx, frame in enumerate(container.decode(video=0)):
            if stop_event.is_set():
                return
            if idx < start_frame or idx % stride != 0:
                continue
            # Time from PTS, never from frame_index / nominal_fps (CLAUDE.md §5.10).
            if frame.pts is not None:
                t_s = float(frame.pts * frame.time_base)
            elif fallback_fps > 0:
                t_s = idx / fallback_fps
            else:
                t_s = float(idx)
            arr = frame.to_ndarray(format="bgr24")
            while not stop_event.is_set():
                try:
                    queue.put((idx, t_s, arr), timeout=0.5)
                    break
                except Full:
                    continue
    finally:
        if not stop_event.is_set():
            queue.put(None)  # sentinel


def _write_part(detections_dir: Path, part_no: int, rows: list[dict]) -> None:
    if not rows:
        return
    table = pa.Table.from_pylist(rows, schema=_SCHEMA)
    part_path = detections_dir / f"part-{part_no:05d}.parquet"
    pq.write_table(table, part_path)


def _write_checkpoint(
    checkpoint_path: Path,
    last_frame_idx: int,
    part_no: int,
    *,
    preset: str | None,
    model: str | None,
    stride: int,
) -> None:
    checkpoint_path.write_text(
        json.dumps(
            {
                "last_frame_idx": int(last_frame_idx),
                "part_no": int(part_no),
                "preset": preset,
                "model": model,
                "stride": int(stride),
            }
        )
    )


def detect_video(
    src: Path,
    detections_dir: Path,
    detector: Detector,
    *,
    stride: int = 1,
    batch_size: int = 8,
    checkpoint_interval: int = 1000,
    resume: bool = True,
    preset: str | None = None,
    model: str | None = None,
    progress_callback=None,
) -> DetectionSummary:
    """Run person detection over a video, writing chunked Parquet + checkpoint.

    The checkpoint stores the detection config (preset/model/stride); a resume is only
    used when that config matches and the previous pass did not complete.
    DE: Personenerkennung über ein Video mit chunked Parquet + Checkpoint.
    """
    detections_dir.mkdir(parents=True, exist_ok=True)
    checkpoint_path = detections_dir / "checkpoint.json"

    container = av.open(str(src))
    video_stream = container.streams.video[0]
    fallback_fps = float(video_stream.average_rate) if video_stream.average_rate else 25.0
    total_frames = int(video_stream.frames or 0)
    if total_frames <= 0 and fallback_fps > 0:
        duration_s = (
            float(video_stream.duration * video_stream.time_base) if video_stream.duration else 0.0
        )
        total_frames = int(round(duration_s * fallback_fps))

    start_frame = 0
    part_no = 0
    if resume and checkpoint_path.exists():
        checkpoint = json.loads(checkpoint_path.read_text())
        same_config = (
            checkpoint.get("preset") == preset
            and checkpoint.get("model") == model
            and int(checkpoint.get("stride", stride)) == stride
        )
        incomplete = int(checkpoint["last_frame_idx"]) < total_frames - 1
        if same_config and incomplete:
            start_frame = int(checkpoint["last_frame_idx"]) + 1
            part_no = int(checkpoint["part_no"]) + 1
        else:
            for part in detections_dir.glob("part-*.parquet"):
                part.unlink()
            start_frame = 0
            part_no = 0

    queue: Queue = Queue(maxsize=batch_size * 4)
    stop_event = threading.Event()
    reader = threading.Thread(
        target=_read_frames,
        args=(container, queue, stride, start_frame, fallback_fps, stop_event),
        daemon=True,
    )
    reader.start()

    frames_processed = 0
    detections = 0
    last_frame_idx = start_frame - 1
    rows: list[dict] = []
    start = time.perf_counter()
    last_callback = start

    def flush() -> None:
        nonlocal rows, part_no
        _write_part(detections_dir, part_no, rows)
        _write_checkpoint(
            checkpoint_path, last_frame_idx, part_no, preset=preset, model=model, stride=stride
        )
        rows = []
        part_no += 1

    try:
        done = False
        while not done:
            batch: list[tuple[int, float, np.ndarray]] = []
            for _ in range(batch_size):
                item = queue.get()
                if item is None:
                    done = True
                    break
                batch.append(item)
            if not batch:
                break

            dets = detector.detect([arr for _, _, arr in batch])
            for (frame_idx, t_s, _arr), det in zip(batch, dets, strict=True):
                frames_processed += 1
                last_frame_idx = frame_idx
                for x1, y1, x2, y2, conf in det.boxes:
                    rows.append(
                        {
                            "frame_idx": int(frame_idx),
                            "t_s": float(t_s),
                            "x1": float(x1),
                            "y1": float(y1),
                            "x2": float(x2),
                            "y2": float(y2),
                            "conf": float(conf),
                        }
                    )
                    detections += 1
                if frames_processed % checkpoint_interval == 0:
                    flush()
                now = time.perf_counter()
                if progress_callback is not None and now - last_callback >= 2.0:
                    progress_callback(frames_processed, total_frames)
                    last_callback = now
    finally:
        stop_event.set()
        reader.join()
        container.close()

    if rows:
        flush()

    elapsed_s = time.perf_counter() - start
    return DetectionSummary(
        frames_processed=frames_processed,
        total_frames=total_frames,
        detections=detections,
        elapsed_s=elapsed_s,
    )
