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
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from queue import Full, Queue
from typing import Protocol

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from volleytrack.cv.schedule import FrameSchedule

_SCHEMA = pa.schema(
    [
        ("frame_idx", pa.int32()),
        ("t_s", pa.float64()),
        ("x1", pa.float32()),
        ("y1", pa.float32()),
        ("x2", pa.float32()),
        ("y2", pa.float32()),
        ("conf", pa.float32()),
        # 17 COCO keypoints, flat [x, y, conf] × 17; null for box-only detectors.
        # DE: 17 COCO-Punkte, flach [x, y, conf] × 17; null bei reinen Box-Detektoren.
        ("kp", pa.list_(pa.float32(), 51)),
    ]
)


@dataclass
class Detections:
    """Detections for one frame.

    ``boxes`` is an (N, 5) float32 array of ``[x1, y1, x2, y2, conf]`` in proxy pixel
    coordinates, person class only. ``keypoints`` is an optional (N, 17, 3) array of
    ``[x, y, conf]`` per COCO keypoint (pose models).
    DE: Erkennungen eines Frames in Proxy-Pixelkoordinaten (nur Person-Klasse), optional
    mit 17 Körperpunkten je Person (Pose-Modelle).
    """

    boxes: np.ndarray
    keypoints: np.ndarray | None = None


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
    # Second pass on an enlarged crop of the far half (needs a calibration, SPEC §5.4).
    # DE: Zweiter Durchlauf auf einem vergrößerten Ausschnitt der hinteren Hälfte.
    far_crop: bool = False
    # Enlargement and size cap of the far-half crop (cloud GPUs afford more pixels).
    # DE: Vergrößerung und Obergrenze des Ausschnitts (Cloud-GPUs schaffen mehr Pixel).
    far_crop_zoom: float = 1.6
    far_crop_max: int = 1440
    # Runs on a rented GPU through Modal instead of the local one (D39).
    # DE: Läuft auf einer gemieteten GPU über Modal statt lokal (D39).
    cloud: bool = False
    # Less GPU work: one pass for players and ball, detailed only during play (cv/eco.py, D41).
    # DE: Weniger GPU-Arbeit: ein Durchlauf für Spieler und Ball, genau nur im Spiel (D41).
    eco: bool = False


# YOLO11 pose models: one pass gives the person box and 17 body keypoints (D30).
# DE: YOLO11-Pose-Modelle: ein Durchlauf liefert Box und 17 Körperpunkte (D30).
PRESETS: dict[str, DetectionPreset] = {
    "fast": DetectionPreset(model="yolo11n-pose.pt", imgsz=960, stride=2),
    "balanced": DetectionPreset(model="yolo11s-pose.pt", imgsz=1280, stride=1, far_crop=True),
    "accurate": DetectionPreset(model="yolo11m-pose.pt", imgsz=1280, stride=1, far_crop=True),
    # Same model as "accurate" on fewer frames, so a found player is found just as well.
    # DE: Gleiches Modell wie "accurate" auf weniger Frames.
    "eco": DetectionPreset(model="yolo11m-pose.pt", imgsz=1280, stride=2, far_crop=True, eco=True),
    # Largest pose model at full proxy width plus a stronger far-half zoom; too heavy for
    # the 6 GB laptop GPU, so it only runs in the cloud.
    # DE: Größtes Pose-Modell in voller Proxy-Breite plus stärkerer Zoom der hinteren
    # Hälfte; zu schwer für die 6-GB-GPU, daher nur in der Cloud.
    "cloud": DetectionPreset(
        model="yolo11x-pose.pt",
        imgsz=1920,
        stride=1,
        far_crop=True,
        far_crop_zoom=2.0,
        far_crop_max=1920,
        cloud=True,
    ),
}

# The far-half crop is enlarged about this much by the model's input size, within limits.
# DE: Der Ausschnitt wird über die Eingabegröße etwa so stark vergrößert (begrenzt).
FAR_CROP_ZOOM = 1.6
FAR_CROP_IMGSZ_RANGE = (640, 1440)


def far_crop_imgsz(
    crop: tuple[int, int, int, int],
    *,
    zoom: float = FAR_CROP_ZOOM,
    max_size: int = FAR_CROP_IMGSZ_RANGE[1],
) -> int:
    """Model input size for a crop: ``zoom`` × its long side, multiple of 32."""
    long_side = max(crop[2] - crop[0], crop[3] - crop[1])
    size = int(round(zoom * long_side / 32.0)) * 32
    return max(FAR_CROP_IMGSZ_RANGE[0], min(max_size, size))


def box_iou(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """IoU of every box in ``a`` (N, ≥4) with every box in ``b`` (M, ≥4) → (N, M)."""
    x1 = np.maximum(a[:, None, 0], b[None, :, 0])
    y1 = np.maximum(a[:, None, 1], b[None, :, 1])
    x2 = np.minimum(a[:, None, 2], b[None, :, 2])
    y2 = np.minimum(a[:, None, 3], b[None, :, 3])
    inter = np.clip(x2 - x1, 0, None) * np.clip(y2 - y1, 0, None)
    area_a = (a[:, 2] - a[:, 0]) * (a[:, 3] - a[:, 1])
    area_b = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    return inter / np.maximum(area_a[:, None] + area_b[None, :] - inter, 1e-6)


class CropDetector:
    """Full-frame detection plus a second pass on an enlarged crop (the far half).

    Far players are small and partly hidden by the net; the crop is fed to the model at
    a larger input size, so they get more pixels. Crop boxes are moved back to frame
    coordinates; boxes cut by the crop border (not the frame border) are dropped, and a
    full-frame box that overlaps a crop box (IoU ≥ ``iou``) gives way to it, because the
    enlarged view has the better keypoints.
    DE: Ganzbild-Erkennung plus zweiter Lauf auf einem vergrößerten Ausschnitt (hintere
    Hälfte). Am Ausschnittrand abgeschnittene Boxen fallen weg; überlappende Ganzbild-Boxen
    weichen der Ausschnitt-Box (bessere Körperpunkte).
    """

    def __init__(
        self,
        full: Detector,
        crop_detector: Detector,
        crop: tuple[int, int, int, int],
        *,
        iou: float = 0.5,
        edge_px: float = 3.0,
    ) -> None:
        self._full = full
        self._crop_detector = crop_detector
        self._crop = crop
        self._iou = iou
        self._edge = edge_px

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        x0, y0, x1, y1 = self._crop
        full = self._full.detect(frames)
        crops = self._crop_detector.detect([np.ascontiguousarray(f[y0:y1, x0:x1]) for f in frames])
        return [
            self._merge(f, c, frame.shape[1], frame.shape[0])
            for f, c, frame in zip(full, crops, frames, strict=True)
        ]

    def _merge(self, full: Detections, crop: Detections, width: int, height: int) -> Detections:
        x0, y0, x1, y1 = self._crop
        boxes = crop.boxes.copy()
        kps = None if crop.keypoints is None else crop.keypoints.copy()
        if len(boxes):
            # Drop boxes cut by an inner crop border.
            # DE: Boxen verwerfen, die ein innerer Ausschnittrand abschneidet.
            w, h = x1 - x0, y1 - y0
            e = self._edge
            cut = (
                ((boxes[:, 0] <= e) & (x0 > 0))
                | ((boxes[:, 1] <= e) & (y0 > 0))
                | ((boxes[:, 2] >= w - e) & (x1 < width))
                | ((boxes[:, 3] >= h - e) & (y1 < height))
            )
            boxes = boxes[~cut]
            kps = None if kps is None else kps[~cut]
            boxes[:, [0, 2]] += x0
            boxes[:, [1, 3]] += y0
            if kps is not None:
                kps[:, :, 0] += x0
                kps[:, :, 1] += y0
        if not len(boxes):
            return full
        keep_full = np.ones(len(full.boxes), dtype=bool)
        if len(full.boxes):
            keep_full = box_iou(full.boxes, boxes).max(axis=1) < self._iou
        merged_boxes = np.concatenate([full.boxes[keep_full], boxes]).astype(np.float32)
        if not keep_full.any():
            merged_kps = kps  # an empty full-frame result carries no keypoint array
        elif full.keypoints is not None and kps is not None:
            merged_kps = np.concatenate([full.keypoints[keep_full], kps]).astype(np.float32)
        else:
            merged_kps = None
        return Detections(boxes=merged_boxes, keypoints=merged_kps)


DEFAULT_PRESET = "balanced"


def fake_keypoints(box: np.ndarray) -> np.ndarray:
    """A plausible standing skeleton inside ``box`` (17, 3) — for tests and the fake detector.

    DE: Plausibles stehendes Skelett innerhalb der Box — für Tests und den Fake-Detektor.
    """
    x1, y1, x2, y2 = (float(v) for v in box[:4])
    w, h = x2 - x1, y2 - y1
    # (x, y) as fractions of the box for the COCO-17 order.
    # DE: (x, y) als Anteile der Box in COCO-17-Reihenfolge.
    rel = [
        (0.5, 0.08), (0.45, 0.06), (0.55, 0.06), (0.4, 0.08), (0.6, 0.08),
        (0.3, 0.2), (0.7, 0.2), (0.25, 0.38), (0.75, 0.38), (0.25, 0.52), (0.75, 0.52),
        (0.38, 0.55), (0.62, 0.55), (0.38, 0.77), (0.62, 0.77), (0.38, 0.97), (0.62, 0.97),
    ]  # fmt: skip
    return np.array([[x1 + fx * w, y1 + fy * h, 0.9] for fx, fy in rel], dtype=np.float32)


class FakeDetector:
    """Deterministic detector for tests — returns the same fixed person box per frame.

    With ``pose=True`` (default) it also returns a fixed standing skeleton in the box.
    DE: Deterministischer Detektor für Tests; mit ``pose=True`` auch ein festes Skelett.
    """

    def __init__(
        self,
        box: tuple[float, float, float, float, float] = (10, 10, 60, 110, 0.9),
        *,
        pose: bool = True,
    ) -> None:
        self._box = np.asarray(box, dtype=np.float32)
        self._kp = fake_keypoints(self._box)[None] if pose else None

    def detect(self, frames: list[np.ndarray]) -> list[Detections]:
        return [
            Detections(
                boxes=self._box.reshape(1, 5).copy(),
                keypoints=None if self._kp is None else self._kp.copy(),
            )
            for _ in frames
        ]


class UltralyticsDetector:
    """YOLO detector backed by ultralytics (person class only).

    ultralytics/torch are imported lazily so this module imports without the ``gpu`` extra.
    DE: ultralytics/torch werden lazy importiert, damit dieses Modul ohne das ``gpu``-Extra lädt.
    """

    def __init__(
        self,
        model_name: str = "yolo11s-pose.pt",
        imgsz: int | list[int] = 1280,
        # Low on purpose: ByteTrack uses boxes between 0.1 and its activation threshold
        # to keep tracks alive; at 0.25 that second stage never got any boxes.
        # DE: Absichtlich niedrig: ByteTrack nutzt Boxen zwischen 0.1 und seiner
        # Aktivierungsschwelle, um Tracks zu halten; bei 0.25 bekam diese Stufe nichts.
        conf: float = 0.1,
        device: str = "cuda:0",
        half: bool = True,
        task: str | None = None,  # needed for .engine files, .pt files know it
    ) -> None:
        try:
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover - needs the gpu extra
            raise RuntimeError(
                "ultralytics is required for real detection; run `uv sync --extra gpu`"
            ) from exc
        self._model = YOLO(model_name, task=task)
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
            # Pose models fill ``keypoints`` (N, 17, 3); plain detectors leave it None.
            # DE: Pose-Modelle füllen ``keypoints`` (N, 17, 3); reine Detektoren nicht.
            kps = getattr(result, "keypoints", None)
            keypoints = (
                kps.data.detach().cpu().numpy().astype(np.float32)
                if kps is not None and kps.data is not None and kps.data.shape[-1] == 3
                else None
            )
            out.append(Detections(boxes=np.concatenate([xyxy, confs], axis=1), keypoints=keypoints))
        return out


@dataclass
class DetectionSummary:
    """Result of a detection pass.

    DE: Ergebnis eines Erkennungslaufs.
    """

    frames_processed: int  # frames run through the detector in this call
    total_frames: int
    detections: int  # boxes in all parts, resumed ones included
    elapsed_s: float
    frames_resumed: int = 0  # frames already done by an earlier, interrupted run
    paused_s: float = 0.0  # part of elapsed_s spent waiting for the GPU to cool down

    @property
    def frames_done(self) -> int:
        """Frames covered by the detection parts in total (resumed + this call)."""
        return self.frames_resumed + self.frames_processed

    @property
    def processing_fps(self) -> float:
        busy_s = self.elapsed_s - self.paused_s
        return self.frames_processed / busy_s if busy_s > 0 else 0.0


def _read_frames(
    container: av.container.InputContainer,
    queue: Queue,
    wants: Callable[[int], bool],
    fallback_fps: float,
    stop_event: threading.Event,
    errors: list[BaseException],
) -> None:
    """Decode in presentation order and push wanted (frame_idx, t_s, array) into the queue.

    A decode error is stored in ``errors`` for the main thread; the ``None`` sentinel is
    always sent (unless the consumer stopped), so the consumer never waits forever.
    DE: Decodierfehler landen in ``errors``; das Sentinel wird immer gesendet, damit der
    Verbraucher nie ewig wartet.
    """

    def put(item) -> bool:
        # Bounded waits so a stopped consumer (e.g. detector crash) cannot block us.
        # DE: Begrenzte Wartezeit, damit ein gestoppter Verbraucher uns nicht blockiert.
        while not stop_event.is_set():
            try:
                queue.put(item, timeout=0.5)
                return True
            except Full:
                continue
        return False

    try:
        for idx, frame in enumerate(container.decode(video=0)):
            if stop_event.is_set():
                return
            if not wants(idx):
                continue
            # Time from PTS, never from frame_index / nominal_fps (CLAUDE.md §5.10).
            if frame.pts is not None:
                t_s = float(frame.pts * frame.time_base)
            elif fallback_fps > 0:
                t_s = idx / fallback_fps
            else:
                t_s = float(idx)
            arr = frame.to_ndarray(format="bgr24")
            if not put((idx, t_s, arr)):
                return
    except BaseException as exc:  # noqa: BLE001 - re-raised in the main thread
        errors.append(exc)
    finally:
        put(None)  # sentinel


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
    frames_done: int,
    complete: bool,
) -> None:
    # Write aside and rename: a power cut must not leave half a file.
    # DE: Daneben schreiben und umbenennen; ein Absturz hinterlässt keine halbe Datei.
    tmp = checkpoint_path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(
            {
                "last_frame_idx": int(last_frame_idx),
                "part_no": int(part_no),
                "preset": preset,
                "model": model,
                "stride": int(stride),
                "frames_done": int(frames_done),
                "complete": bool(complete),
            }
        )
    )
    tmp.replace(checkpoint_path)


def _read_checkpoint(checkpoint_path: Path) -> dict | None:
    """The stored checkpoint; None when missing or unreadable (then start fresh)."""
    try:
        data = json.loads(checkpoint_path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def pass_interrupted(detections_dir: Path) -> bool:
    """Whether the detections in this folder cover only the start of the video.

    False for passes of older versions, which did not note it.
    DE: Ob die Erkennungen nur den Anfang des Videos abdecken; False bei Läufen älterer
    Versionen, die das nicht vermerkten.
    """
    checkpoint = _read_checkpoint(detections_dir / "checkpoint.json")
    return checkpoint is not None and checkpoint.get("complete") is False


def pass_model(detections_dir: Path) -> str | None:
    """The model label the detections in this folder were made with; None when unknown."""
    checkpoint = _read_checkpoint(detections_dir / "checkpoint.json")
    return None if checkpoint is None else checkpoint.get("model")


def _count_detections(detections_dir: Path) -> int:
    return sum(
        pq.ParquetFile(part).metadata.num_rows
        for part in sorted(detections_dir.glob("part-*.parquet"))
    )


@dataclass(frozen=True)
class DetectionStream:
    """One detector with its own output folder and frames in a (shared) pass.

    DE: Ein Detektor mit eigenem Ausgabeordner und eigenen Frames in einem Durchlauf.
    """

    detections_dir: Path
    detector: Detector
    schedule: FrameSchedule = field(default_factory=FrameSchedule)
    batch_size: int = 8
    preset: str | None = None
    model: str | None = None


class _StreamWriter:
    """Batches, Parquet parts and checkpoint of one stream.

    DE: Batches, Parquet-Teile und Checkpoint eines Streams.
    """

    def __init__(self, stream: DetectionStream, checkpoint_interval: int, resume: bool) -> None:
        self.stream = stream
        self._interval = checkpoint_interval
        self._dir = stream.detections_dir
        self._checkpoint_path = self._dir / "checkpoint.json"
        self.start_frame = 0
        self.frames_resumed = 0
        self.frames_processed = 0
        self._part_no = 0
        self._rows: list[dict] = []
        self._batch: list[tuple[int, float, np.ndarray]] = []

        self._dir.mkdir(parents=True, exist_ok=True)
        # Resume only an explicitly incomplete pass with the same config. A finished pass, a
        # config change or an old checkpoint without the ``complete`` flag starts fresh: the
        # old heuristic (last frame < container frame count) misfired when the container
        # over-reported frames, and the "resumed" run then decoded nothing (0 frames).
        # DE: Nur einen ausdrücklich unvollständigen Lauf mit gleicher Konfiguration
        # fortsetzen; sonst frisch starten (die alte Heuristik setzte fort und decodierte
        # 0 Frames).
        stride = stream.schedule.stride
        checkpoint = _read_checkpoint(self._checkpoint_path) if resume else None
        if checkpoint is not None and (
            checkpoint.get("complete") is False
            and checkpoint.get("preset") == stream.preset
            and checkpoint.get("model") == stream.model
            and int(checkpoint.get("stride", stride)) == stride
        ):
            self.start_frame = int(checkpoint["last_frame_idx"]) + 1
            self._part_no = int(checkpoint["part_no"]) + 1
            self.frames_resumed = int(checkpoint.get("frames_done", 0))
        else:
            for part in self._dir.glob("part-*.parquet"):
                part.unlink()
            self._checkpoint_path.unlink(missing_ok=True)
        self._last_frame_idx = self.start_frame - 1

    @property
    def frames_done(self) -> int:
        return self.frames_resumed + self.frames_processed

    def wants(self, frame_idx: int) -> bool:
        return frame_idx >= self.start_frame and self.stream.schedule.wants(frame_idx)

    def add(self, item: tuple[int, float, np.ndarray]) -> bool:
        """Queue a frame; True when the batch is full (DE: True, wenn der Batch voll ist)."""
        self._batch.append(item)
        return len(self._batch) >= self.stream.batch_size

    def run_batch(self) -> None:
        batch, self._batch = self._batch, []
        if not batch:
            return
        dets = self.stream.detector.detect([arr for _, _, arr in batch])
        for (frame_idx, t_s, _arr), det in zip(batch, dets, strict=True):
            self.frames_processed += 1
            self._last_frame_idx = frame_idx
            for k, (x1, y1, x2, y2, conf) in enumerate(det.boxes):
                self._rows.append(
                    {
                        "frame_idx": int(frame_idx),
                        "t_s": float(t_s),
                        "x1": float(x1),
                        "y1": float(y1),
                        "x2": float(x2),
                        "y2": float(y2),
                        "conf": float(conf),
                        "kp": (
                            det.keypoints[k].reshape(-1).tolist()
                            if det.keypoints is not None
                            else None
                        ),
                    }
                )
            if self.frames_processed % self._interval == 0:
                self.flush()

    def flush(self, *, complete: bool = False) -> None:
        _write_part(self._dir, self._part_no, self._rows)
        _write_checkpoint(
            self._checkpoint_path,
            self._last_frame_idx,
            self._part_no,
            preset=self.stream.preset,
            model=self.stream.model,
            stride=self.stream.schedule.stride,
            frames_done=self.frames_done,
            complete=complete,
        )
        self._rows = []
        self._part_no += 1


def detect_streams(
    src: Path,
    streams: list[DetectionStream],
    *,
    checkpoint_interval: int = 1000,
    resume: bool = True,
    progress_callback: Callable[[int, int], None] | None = None,
    between_batches: Callable[[], float] | None = None,
    open_video: Callable[[Path], av.container.InputContainer] | None = None,
) -> list[DetectionSummary]:
    """Run several detectors over one video while decoding it only once.

    Every stream picks its own frames and writes chunked Parquet + checkpoint into its own
    folder; the checkpoint stores the detection config (preset/model/stride), and a resume is
    only used when that config matches and the previous pass did not complete.
    ``between_batches`` may wait (GPU cooling) and returns the seconds waited so far.
    DE: Mehrere Detektoren über ein Video laufen lassen und es nur einmal decodieren. Jeder
    Stream wählt seine Frames und schreibt in seinen Ordner. ``between_batches`` darf warten
    (GPU-Kühlung) und liefert die bisher gewartete Zeit in Sekunden.
    """
    container = (open_video or _open_video)(src)
    video_stream = container.streams.video[0]
    fallback_fps = float(video_stream.average_rate) if video_stream.average_rate else 25.0
    total_frames = int(video_stream.frames or 0)
    if total_frames <= 0 and fallback_fps > 0:
        duration_s = (
            float(video_stream.duration * video_stream.time_base) if video_stream.duration else 0.0
        )
        total_frames = int(round(duration_s * fallback_fps))

    writers = [_StreamWriter(stream, checkpoint_interval, resume) for stream in streams]
    # Expected number of frames that go through the detectors (stride-aware).
    # DE: Erwartete Anzahl Frames durch die Detektoren (mit Stride).
    expected_frames = (
        sum(stream.schedule.count(total_frames) for stream in streams) if total_frames > 0 else 0
    )

    queue: Queue = Queue(maxsize=max(stream.batch_size for stream in streams) * 4)
    stop_event = threading.Event()
    reader_errors: list[BaseException] = []
    reader = threading.Thread(
        target=_read_frames,
        args=(
            container,
            queue,
            lambda idx: any(writer.wants(idx) for writer in writers),
            fallback_fps,
            stop_event,
            reader_errors,
        ),
        daemon=True,
    )
    reader.start()

    start = time.perf_counter()
    last_callback = start
    paused_s = 0.0

    def run(writer: _StreamWriter) -> None:
        nonlocal last_callback, paused_s
        writer.run_batch()
        now = time.perf_counter()
        if progress_callback is not None and now - last_callback >= 2.0:
            progress_callback(sum(w.frames_done for w in writers), expected_frames)
            last_callback = now
        if between_batches is not None:
            paused_s = between_batches()

    try:
        while (item := queue.get()) is not None:
            for writer in writers:
                if writer.wants(item[0]) and writer.add(item):
                    run(writer)
        if not reader_errors:
            for writer in writers:
                run(writer)
    finally:
        stop_event.set()
        reader.join()
        container.close()

    if reader_errors:
        # Keep the last complete chunk; a retry resumes from the checkpoint.
        # DE: Letzten vollständigen Chunk behalten; ein Retry setzt am Checkpoint fort.
        raise RuntimeError(f"video decoding failed: {reader_errors[0]}") from reader_errors[0]

    for writer in writers:
        writer.flush(complete=True)
    if progress_callback is not None:
        progress_callback(sum(w.frames_done for w in writers), expected_frames)

    elapsed_s = time.perf_counter() - start
    return [
        DetectionSummary(
            frames_processed=writer.frames_processed,
            total_frames=total_frames,
            detections=_count_detections(writer.stream.detections_dir),
            elapsed_s=elapsed_s,
            frames_resumed=writer.frames_resumed,
            paused_s=paused_s,
        )
        for writer in writers
    ]


def _open_video(src: Path) -> av.container.InputContainer:
    return av.open(str(src))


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
    progress_callback: Callable[[int, int], None] | None = None,
) -> DetectionSummary:
    """Run one detector over a video, writing chunked Parquet + checkpoint.

    DE: Einen Detektor über ein Video laufen lassen, mit Parquet-Teilen + Checkpoint.
    """
    stream = DetectionStream(
        detections_dir=detections_dir,
        detector=detector,
        schedule=FrameSchedule(stride),
        batch_size=batch_size,
        preset=preset,
        model=model,
    )
    return detect_streams(
        src,
        [stream],
        checkpoint_interval=checkpoint_interval,
        resume=resume,
        progress_callback=progress_callback,
    )[0]
