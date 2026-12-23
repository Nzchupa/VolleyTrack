"""The nine-frame ball network with its bundled weights (needs torch, runs on the CPU).

DE: Das Neun-Frame-Ballnetz mit den mitgelieferten Gewichten (braucht torch, läuft auf der CPU).
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

pytest.importorskip("torch")

from volleytrack.cv.ball_net import (  # noqa: E402
    CLIP,
    SequenceBallDetector,
    clip_starts,
    decode_grid,
    load_ball_net,
    save_ball_net,
)


def test_clips_cover_every_frame() -> None:
    assert clip_starts(5) == [0]
    assert clip_starts(9) == [0]
    assert clip_starts(18) == [0, 9]
    assert clip_starts(20) == [0, 9, 11]


def test_grid_to_boxes() -> None:
    grid = np.zeros((4, 36, 64), dtype=np.float32)
    grid[:, 10, 20] = 0.9, 0.5, 0.25, 0.005
    grid[:, 10, 21] = 0.4, 0.1, 0.25, 0.005  # the same ball, seen by the next cell
    grid[:, 30, 5] = 0.3, 0.0, 0.0, 0.01
    boxes = decode_grid(grid, 1920, 1080, conf=0.2, max_candidates=10)
    assert len(boxes) == 2
    np.testing.assert_allclose(boxes[0], [605.4, 297.9, 624.6, 317.1, 0.9], atol=0.1)
    assert len(decode_grid(grid, 1920, 1080, conf=0.2, max_candidates=1)) == 1


def _frames(count: int) -> list[np.ndarray]:
    """A light ball flying in an arc before a dark hall, with a lamp that stays put."""
    rng = np.random.default_rng(0)
    wall = cv2.GaussianBlur(rng.integers(40, 90, (720, 1280, 3), dtype=np.uint8), (0, 0), 6)
    out = []
    for k in range(count):
        frame = wall.copy()
        cv2.circle(frame, (200, 100), 9, (235, 235, 235), -1, cv2.LINE_AA)
        cv2.circle(frame, _ball(k), 9, (225, 230, 235), -1, cv2.LINE_AA)
        out.append(frame)
    return out


def _ball(k: int) -> tuple[int, int]:
    return 400 + 14 * k, int(350 - 12 * k + 0.5 * k * k)


def test_finds_the_flying_ball_and_not_the_lamp() -> None:
    found = SequenceBallDetector(device="cpu").detect(_frames(20))
    assert len(found) == 20
    hits = 0
    for k, det in enumerate(found):
        if len(det.boxes):
            x1, y1, x2, y2, _ = det.boxes[0]
            x, y = _ball(k)
            hits += abs((x1 + x2) / 2 - x) < 8 and abs((y1 + y2) / 2 - y) < 8
    assert hits >= 17


def test_fewer_frames_than_a_clip() -> None:
    detector = SequenceBallDetector(device="cpu")
    assert detector.detect([]) == []
    assert len(detector.detect(_frames(CLIP - 4))) == CLIP - 4


def test_weights_survive_saving(tmp_path) -> None:
    net = load_ball_net()
    save_ball_net(net, tmp_path / "copy.npz")
    copy = load_ball_net(tmp_path / "copy.npz")
    for name, value in net.state_dict().items():
        assert (copy.state_dict()[name] == value).all()
