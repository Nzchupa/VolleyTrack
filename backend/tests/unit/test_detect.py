"""Tests for cv/detect.py (FakeDetector — no GPU/network).

DE: Tests für cv/detect.py (FakeDetector — ohne GPU/Netzwerk).
"""

from __future__ import annotations

import json

import numpy as np
import pyarrow.parquet as pq

from volleytrack.cv.detect import DEFAULT_PRESET, PRESETS, FakeDetector, detect_video


def test_presets_table() -> None:
    assert set(PRESETS) == {"fast", "balanced", "accurate"}
    assert DEFAULT_PRESET == "balanced"
    assert PRESETS["balanced"].model == "yolo11s.pt"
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
    assert table.column_names == ["frame_idx", "t_s", "x1", "y1", "x2", "y2", "conf"]


def test_detect_video_resumes_from_checkpoint(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    detect_video(sample_video, detections_dir, FakeDetector(), checkpoint_interval=10)

    # Simulate a crash after part 0: drop later parts and rewind the checkpoint.
    for part in detections_dir.glob("part-0000[12].parquet"):
        part.unlink()
    (detections_dir / "checkpoint.json").write_text(json.dumps({"last_frame_idx": 9, "part_no": 0}))

    summary = detect_video(sample_video, detections_dir, FakeDetector(), checkpoint_interval=10)
    assert summary.frames_processed == 15  # frames 10..24 re-processed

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
            {"last_frame_idx": 9, "part_no": 0, "preset": None, "model": "yolo11s.pt", "stride": 1}
        )
    )
    summary = detect_video(
        sample_video, detections_dir, detector, checkpoint_interval=10, model="yolo11n.pt"
    )
    assert summary.frames_processed == 25  # fresh start, not resumed from frame 10
