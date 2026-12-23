"""Tests for cv/detect.py (FakeDetector — no GPU/network).

DE: Tests für cv/detect.py (FakeDetector — ohne GPU/Netzwerk).
"""

from __future__ import annotations

import json
import threading
from queue import Queue

import numpy as np
import pyarrow.parquet as pq
import pytest

from volleytrack.cv.detect import (
    DEFAULT_PRESET,
    PRESETS,
    FakeDetector,
    _read_frames,
    detect_video,
)


def test_presets_table() -> None:
    assert set(PRESETS) == {"fast", "balanced", "accurate", "eco", "cloud"}
    assert [name for name, cfg in PRESETS.items() if cfg.cloud] == ["cloud"]
    assert PRESETS["cloud"].model == "yolo11x-pose.pt"
    assert DEFAULT_PRESET == "balanced"
    assert PRESETS["balanced"].model == "yolo11s-pose.pt"
    assert PRESETS["fast"].stride == 2
    assert PRESETS["accurate"].imgsz == 1280


def test_fake_detector_returns_fixed_box() -> None:
    detector = FakeDetector()
    frames = [np.zeros((240, 320, 3), dtype=np.uint8) for _ in range(3)]
    out = detector.detect(frames)
    assert len(out) == 3
    assert all(d.boxes.shape == (1, 5) for d in out)
    np.testing.assert_allclose(out[0].boxes[0], [10, 10, 60, 110, 0.9])


def test_detect_video_writes_parts_and_checkpoint(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    summary = detect_video(sample_video, detections_dir, FakeDetector(), checkpoint_interval=10)

    assert summary.frames_processed == 25
    assert summary.detections == 25  # one fixed box per frame

    parts = sorted(detections_dir.glob("part-*.parquet"))
    assert [p.name for p in parts] == [
        "part-00000.parquet",
        "part-00001.parquet",
        "part-00002.parquet",
    ]
    checkpoint = json.loads((detections_dir / "checkpoint.json").read_text())
    assert checkpoint["last_frame_idx"] == 24
    assert checkpoint["part_no"] == 2

    table = pq.read_table(parts[0])
    assert table.column_names == ["frame_idx", "t_s", "x1", "y1", "x2", "y2", "conf", "kp"]
    kp = table.column("kp").to_pylist()[0]
    assert len(kp) == 51  # 17 keypoints × (x, y, conf)


def test_detect_video_box_only_detector_writes_null_keypoints(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    detect_video(sample_video, detections_dir, FakeDetector(pose=False))
    table = pq.read_table(sorted(detections_dir.glob("part-*.parquet"))[0])
    assert set(table.column("kp").to_pylist()) == {None}


def test_detect_video_resumes_from_checkpoint(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    detect_video(sample_video, detections_dir, FakeDetector(), checkpoint_interval=10)

    # Simulate a crash after part 0: drop later parts and rewind the checkpoint.
    for part in detections_dir.glob("part-0000[12].parquet"):
        part.unlink()
    (detections_dir / "checkpoint.json").write_text(
        json.dumps(
            {
                "last_frame_idx": 9,
                "part_no": 0,
                "preset": None,
                "model": None,
                "stride": 1,
                "frames_done": 10,
                "complete": False,
            }
        )
    )

    summary = detect_video(sample_video, detections_dir, FakeDetector(), checkpoint_interval=10)
    assert summary.frames_processed == 15  # frames 10..24 re-processed
    assert summary.frames_resumed == 10
    assert summary.frames_done == 25
    assert summary.detections == 25
    assert json.loads((detections_dir / "checkpoint.json").read_text())["complete"] is True

    rows = []
    for part in sorted(detections_dir.glob("part-*.parquet")):
        rows.extend(pq.read_table(part).to_pylist())
    frame_idxs = sorted({row["frame_idx"] for row in rows})
    assert frame_idxs == list(range(25))


def test_detect_video_starts_fresh_on_model_mismatch(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    detector = FakeDetector()
    detect_video(sample_video, detections_dir, detector, checkpoint_interval=10, model="yolo11s.pt")
    # Simulate an incomplete checkpoint from a different model.
    (detections_dir / "checkpoint.json").write_text(
        json.dumps(
            {
                "last_frame_idx": 9,
                "part_no": 0,
                "preset": None,
                "model": "yolo11s.pt",
                "stride": 1,
                "complete": False,
            }
        )
    )
    summary = detect_video(
        sample_video, detections_dir, detector, checkpoint_interval=10, model="yolo11n.pt"
    )
    assert summary.frames_processed == 25  # fresh start, not resumed from frame 10


def test_detect_video_rerun_after_complete_pass_starts_fresh(sample_video, tmp_path) -> None:
    # Regression: a finished pass was "resumed" and decoded 0 frames (job showed
    # "0 frames @ 0.0 fps"). A complete or legacy checkpoint must start fresh.
    # DE: Regression: ein fertiger Lauf wurde „fortgesetzt“ und decodierte 0 Frames.
    detections_dir = tmp_path / "detections"
    detect_video(sample_video, detections_dir, FakeDetector(), checkpoint_interval=10)
    summary = detect_video(sample_video, detections_dir, FakeDetector(), checkpoint_interval=10)
    assert summary.frames_processed == 25
    assert summary.detections == 25

    # Legacy checkpoint without the ``complete`` flag, claiming a nearly done pass.
    (detections_dir / "checkpoint.json").write_text(
        json.dumps({"last_frame_idx": 23, "part_no": 2})
    )
    summary = detect_video(sample_video, detections_dir, FakeDetector(), checkpoint_interval=10)
    assert summary.frames_processed == 25
    assert summary.frames_resumed == 0


def test_detect_video_progress_is_stride_aware(sample_video, tmp_path) -> None:
    calls: list[tuple[int, int]] = []
    detect_video(
        sample_video,
        tmp_path / "detections",
        FakeDetector(),
        stride=2,
        progress_callback=lambda done, total: calls.append((done, total)),
    )
    # 25 frames at stride 2 → frames 0, 2, …, 24 = 13 detector frames; ends at 100 %.
    assert calls[-1] == (13, 13)


class _BrokenDetector:
    def detect(self, frames):
        raise RuntimeError("cuda out of memory")


def test_detect_video_detector_error_does_not_hang(sample_video, tmp_path) -> None:
    # The reader thread must not block on a full queue after the consumer died.
    # DE: Der Leser-Thread darf nach dem Tod des Verbrauchers nicht blockieren.
    with pytest.raises(RuntimeError, match="out of memory"):
        detect_video(sample_video, tmp_path / "detections", _BrokenDetector(), batch_size=1)


def test_read_frames_reports_decode_error_and_sends_sentinel() -> None:
    class _Container:
        def decode(self, video: int):
            raise ValueError("corrupt HEVC slice")
            yield  # pragma: no cover - makes this a generator

    queue: Queue = Queue(maxsize=2)
    errors: list[BaseException] = []
    _read_frames(_Container(), queue, lambda _idx: True, 25.0, threading.Event(), errors)
    assert queue.get_nowait() is None
    assert isinstance(errors[0], ValueError)


class _ListDetector:
    """Returns the given Detections for every frame (box coords in the input's space)."""

    def __init__(self, det) -> None:
        self.det = det
        self.shapes: list[tuple[int, ...]] = []

    def detect(self, frames):
        self.shapes += [f.shape for f in frames]
        return [self.det for _ in frames]


def test_crop_detector_merges_far_boxes_and_prefers_the_crop() -> None:
    from volleytrack.cv.detect import CropDetector, Detections, fake_keypoints, far_crop_imgsz

    near = np.array([100, 600, 160, 800, 0.9], dtype=np.float32)
    far_full = np.array([1000, 300, 1030, 380, 0.2], dtype=np.float32)
    full = Detections(
        boxes=np.stack([near, far_full]),
        keypoints=np.stack([fake_keypoints(near), fake_keypoints(far_full)]),
    )
    # In crop space (crop starts at 800, 200): same far player, a second one, and a box
    # cut by the crop's left border.
    # DE: Im Ausschnitt: derselbe hintere Spieler, ein zweiter und eine am Rand geschnittene Box.
    crop_boxes = np.array(
        [[201, 101, 229, 179, 0.6], [400, 100, 430, 180, 0.5], [0, 90, 20, 170, 0.4]],
        dtype=np.float32,
    )
    crop = Detections(boxes=crop_boxes, keypoints=np.stack([fake_keypoints(b) for b in crop_boxes]))
    full_det, crop_det = _ListDetector(full), _ListDetector(crop)
    detector = CropDetector(full_det, crop_det, (800, 200, 1400, 500))
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    [out] = detector.detect([frame])

    assert crop_det.shapes == [(300, 600, 3)]
    assert len(out.boxes) == 3  # near (full), far player (crop), second far player (crop)
    assert out.keypoints is not None and out.keypoints.shape == (3, 17, 3)
    xs = sorted(round(float(b[0])) for b in out.boxes)
    assert xs == [100, 1001, 1200]
    far = out.boxes[np.argmin(np.abs(out.boxes[:, 0] - 1001))]
    assert float(far[4]) == pytest.approx(0.6)  # the crop version replaced the full one
    assert float(out.keypoints[1:, :, 1].min()) >= 200  # keypoints moved to frame space
    assert far_crop_imgsz((800, 200, 1400, 500)) == 960
    assert far_crop_imgsz((800, 200, 1400, 500), zoom=2.0, max_size=1920) == 1216


def test_crop_detector_keeps_crop_keypoints_when_full_frame_is_empty() -> None:
    from volleytrack.cv.detect import CropDetector, Detections, fake_keypoints

    empty = Detections(boxes=np.empty((0, 5), dtype=np.float32))
    box = np.array([[50, 50, 80, 130, 0.5]], dtype=np.float32)
    crop = Detections(boxes=box, keypoints=fake_keypoints(box[0])[None])
    detector = CropDetector(_ListDetector(empty), _ListDetector(crop), (800, 200, 1400, 500))
    [out] = detector.detect([np.zeros((1080, 1920, 3), dtype=np.uint8)])
    assert out.keypoints is not None and out.keypoints.shape == (1, 17, 3)


def test_detect_video_ignores_a_truncated_checkpoint(sample_video, tmp_path) -> None:
    # Regression: half a file (power cut) made every later run of this video fail.
    # DE: Regression: eine halbe Datei ließ jeden weiteren Lauf dieses Videos scheitern.
    detections_dir = tmp_path / "detections"
    detections_dir.mkdir()
    (detections_dir / "checkpoint.json").write_text('{"last_fra')
    assert detect_video(sample_video, detections_dir, FakeDetector()).frames_done == 25
