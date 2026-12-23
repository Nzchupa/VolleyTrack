"""Tests for cv/camera_motion.py.

DE: Tests für cv/camera_motion.py.
"""

from __future__ import annotations

import math
import subprocess

import cv2
import numpy as np
import pytest

from volleytrack.cv.camera_motion import compute_shift_px, detect_camera_motion


def _textured_image(height: int = 240, width: int = 320, seed: int = 0) -> np.ndarray:
    """A deterministic grayscale image with clear corners for ORB."""
    rng = np.random.default_rng(seed)
    image = np.full((height, width), 255, dtype=np.uint8)
    for _ in range(50):
        x = int(rng.integers(0, width - 20))
        y = int(rng.integers(0, height - 20))
        box_w = int(rng.integers(10, 40))
        box_h = int(rng.integers(10, 40))
        color = int(rng.integers(0, 256))
        cv2.rectangle(image, (x, y), (x + box_w, y + box_h), color, -1)
    return image


def test_shift_zero_for_identical_images() -> None:
    image = _textured_image()
    assert compute_shift_px(image, image) == pytest.approx(0.0, abs=0.5)


def test_shift_detects_translation() -> None:
    image = _textured_image()
    dx, dy = 12.0, 7.0
    transform = np.float32([[1, 0, dx], [0, 1, dy]])
    shifted = cv2.warpAffine(image, transform, (image.shape[1], image.shape[0]))
    assert compute_shift_px(image, shifted) == pytest.approx(math.hypot(dx, dy), abs=4.0)


def test_detect_camera_motion_returns_none_for_static_video(tmp_path) -> None:
    video = tmp_path / "static.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "smptebars=size=320x240:rate=25",
            "-frames:v",
            "25",
            "-c:v",
            "libx264",
            "-qp",
            "0",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        check=True,
        capture_output=True,
    )
    segments = detect_camera_motion(
        video,
        fps=25.0,
        calibration_frame_idx=0,
        homography=np.eye(3),
        sample_interval_s=0.1,
    )
    assert segments == []


@pytest.mark.parametrize(
    "other",
    [np.roll(_textured_image(), 40, axis=1), np.full((240, 320), 90, dtype=np.uint8)],
    ids=["moved", "covered"],
)
def test_motion_before_the_calibration_frame_is_found(tmp_path, other) -> None:
    # Regression: only frames after the calibration were checked, and a picture without
    # any match (lens covered) counted as "not moved".
    # DE: Regression: nur Frames nach der Kalibrierung wurden geprüft, und ein Bild ohne
    # Übereinstimmung (Linse verdeckt) galt als „nicht bewegt“.
    video = tmp_path / "v.mp4"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (320, 240))
    for image in [other] * 30 + [_textured_image()] * 30:
        writer.write(cv2.cvtColor(image, cv2.COLOR_GRAY2BGR))
    writer.release()
    [segment] = detect_camera_motion(
        video,
        fps=25.0,
        calibration_frame_idx=50,
        homography=np.diag([0.5, 0.5, 1.0]),
        sample_interval_s=0.2,
    )
    assert (segment.frame_start, segment.frame_end) == (0, 30)
