"""Tests for cv/keypoints.py (foot point, torso, compact overlay form).

DE: Tests für cv/keypoints.py.
"""

from __future__ import annotations

import numpy as np

from volleytrack.cv.detect import fake_keypoints
from volleytrack.cv.keypoints import (
    L_ANKLE,
    R_ANKLE,
    compact,
    foot_point,
    torso_center,
    torso_rect,
)

BOX = {"x1": 100.0, "y1": 200.0, "x2": 140.0, "y2": 300.0}


def _row(kp: np.ndarray | None) -> dict:
    return {**BOX, "kp": None if kp is None else kp.reshape(-1).tolist()}


def test_foot_point_prefers_ankles_and_falls_back_to_box() -> None:
    kp = fake_keypoints(np.array([100, 200, 140, 260], dtype=np.float32))  # box cut short
    x, y = foot_point(_row(kp))
    assert x == np.mean(kp[[L_ANKLE, R_ANKLE], 0])
    assert y < 300.0  # ankles, not the (different) row box bottom

    kp[R_ANKLE, 2] = 0.0  # one ankle hidden → the other one
    assert foot_point(_row(kp)) == (float(kp[L_ANKLE, 0]), float(kp[L_ANKLE, 1]))

    kp[L_ANKLE, 2] = 0.0  # both hidden → box bottom-centre
    assert foot_point(_row(kp)) == (120.0, 300.0)
    assert foot_point(_row(None)) == (120.0, 300.0)


def test_torso_rect_and_center_inside_box() -> None:
    kp = fake_keypoints(np.array([100, 200, 140, 300], dtype=np.float32))
    x1, y1, x2, y2 = torso_rect(_row(kp))
    assert 100 < x1 < x2 < 140 and 200 < y1 < y2 < 300
    cx, cy = torso_center(_row(kp))
    assert x1 <= cx <= x2 and y1 <= cy <= y2
    assert torso_rect(_row(None)) is None


def test_compact_marks_invisible_points() -> None:
    kp = fake_keypoints(np.array([100, 200, 140, 300], dtype=np.float32))
    kp[0, 2] = 0.1
    out = compact(kp.reshape(-1).tolist())
    assert len(out) == 34
    assert out[:2] == [-1, -1]
    assert all(isinstance(v, int) for v in out)
    assert compact(None) is None


def test_is_seated() -> None:
    from volleytrack.cv.detect import fake_keypoints
    from volleytrack.cv.keypoints import is_seated

    standing = fake_keypoints(np.array([0, 0, 40, 100], dtype=np.float32)).reshape(-1)
    assert is_seated({"kp": standing.tolist()}) is False
    sitting = standing.reshape(17, 3).copy()
    sitting[13:15, 1] = sitting[11, 1] + 2  # knees at hip height
    assert is_seated({"kp": sitting.reshape(-1).tolist()}) is True
    hidden = sitting.copy()
    hidden[13:15, 2] = 0.0
    assert is_seated({"kp": hidden.reshape(-1).tolist()}) is None
    assert is_seated({"kp": None}) is None
