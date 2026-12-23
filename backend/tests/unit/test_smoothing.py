"""Tests for cv/smoothing.py and the distance of standing players (synthetic paths).

DE: Tests für cv/smoothing.py und die Distanz stehender Spieler (synthetische Wege).
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from volleytrack.cv.geometry import CourtMap
from volleytrack.cv.postprocess import compute_positions
from volleytrack.cv.stats import SPEED_CAP_MPS, player_stats

FPS = 30.0
WHOLE_COURT = np.array([[-4, -8], [13, -8], [13, 26], [-4, 26]], dtype=np.float32)
# Low camera behind the near left corner: one pixel is several centimetres on the far side.
# DE: Tiefe Kamera hinter der nahen linken Ecke: hinten ist ein Pixel mehrere Zentimeter.
COURT = CourtMap(
    cv2.getPerspectiveTransform(
        np.float32([(181, 661), (838, 1005), (720, 539), (1378, 606)]),
        np.float32([(0, 0), (9, 0), (0, 6), (9, 6)]),
    )
)


def _rows(path_m: np.ndarray, *, noise: float = 0.0, seed: int = 0, stride: int = 1) -> list[dict]:
    """Boxes of a 1.8 m person on ``path_m``; ``noise`` = foot jitter per box height."""
    rng = np.random.default_rng(seed)
    feet = COURT.to_image(path_m)
    side = COURT.to_image(path_m + (0.5, 0.0)) - COURT.to_image(path_m - (0.5, 0.0))
    height = 1.8 * np.hypot(*side.T)
    # Errors of a detector last a few frames. DE: Detektorfehler dauern einige Frames.
    jitter = np.stack(
        [np.convolve(rng.normal(size=len(feet) + 4), np.ones(5) / 5**0.5, "valid") for _ in "xy"], 1
    )
    feet = feet + noise * height[:, None] * jitter
    return [
        {
            "frame_idx": f,
            "t_s": f / FPS,
            "track_id": "1",
            "x1": x - h / 5,
            "y1": y - h,
            "x2": x + h / 5,
            "y2": y,
        }
        for f, ((x, y), h) in enumerate(zip(feet, height, strict=True))
        if f % stride == 0
    ]


def _positions(rows: list[dict]):
    return compute_positions(rows, homography=COURT, visible_polygon=WHOLE_COURT, fps=FPS)


def _stay(x_m: float, y_m: float, seconds: float) -> np.ndarray:
    return np.tile([x_m, y_m], (round(seconds * FPS), 1)).astype(float)


@pytest.mark.parametrize("place", [(4.5, 3.0), (4.5, 15.0)])
def test_standing_player_walks_nowhere(place: tuple[float, float]) -> None:
    stats = player_stats(_positions(_rows(_stay(*place, 60), noise=0.02)), fps=FPS)
    assert stats["distance_m"] < 3.0


@pytest.mark.parametrize("stride", [1, 2])
def test_walk_keeps_its_length(stride: int) -> None:
    # Stand, run 6 m in 2 s, stand, come back slowly.
    # DE: Stehen, 6 m in 2 s laufen, stehen, langsam zurück.
    ease = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, 60))
    slow = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, 180))
    path = np.concatenate(
        [
            _stay(1.5, 4.0, 5),
            np.column_stack([1.5 + 6 * ease, np.full(60, 4.0)]),
            _stay(7.5, 4.0, 5),
            np.column_stack([7.5 - 6 * slow, np.full(180, 4.0)]),
            _stay(1.5, 4.0, 5),
        ]
    )
    stats = player_stats(_positions(_rows(path, noise=0.02, stride=stride)), fps=FPS)
    assert stats["distance_m"] == pytest.approx(12.0, rel=0.08)
    assert stats["max_speed_mps"] == pytest.approx(3 * np.pi / 2, rel=0.12)


def test_hidden_feet_do_not_throw_the_player_across_the_court() -> None:
    # For 6 frames the net hides the legs and the box ends at the hips.
    # DE: 6 Frames lang verdeckt das Netz die Beine, die Box endet an der Hüfte.
    rows = _rows(_stay(4.5, 13.0, 8), noise=0.01)
    for row in rows[100:106]:
        row["y2"] -= 0.4 * (row["y2"] - row["y1"])
    positions = _positions(rows)
    assert positions.column("speed_mps").max() < 3.0
    assert np.abs(positions.column("y_m") - 13.0).max() < 1.0


def test_track_that_jumps_to_another_person_is_no_run() -> None:
    path = np.concatenate([_stay(1.0, 3.0, 4), _stay(8.0, 6.0, 4)])
    positions = _positions(_rows(path, noise=0.01))
    assert (positions.column("speed_mps") > SPEED_CAP_MPS).sum() == 1
    # Both sides of the jump stay where they were. DE: Beide Seiten bleiben, wo sie waren.
    assert np.abs(positions.column("x_m")[:120] - 1.0).max() < 0.3
    assert np.abs(positions.column("x_m")[120:] - 8.0).max() < 0.3
    stats = player_stats(positions, fps=FPS)
    assert stats["distance_m"] < 1.0
    assert stats["max_speed_mps"] < 1.0


def test_short_gap_is_filled_and_marked() -> None:
    path = np.column_stack([np.linspace(1, 8, 90), np.full(90, 4.0)])
    rows = _rows(path)
    positions = _positions(rows[:40] + rows[50:])
    assert len(positions) == 90
    assert positions.column("interpolated").sum() == 10
    np.testing.assert_allclose(positions.column("x_m")[40:50], path[40:50, 0], atol=0.05)


def test_very_short_tracks_do_not_fail() -> None:
    for frames in (1, 2, 3):
        assert len(_positions(_rows(_stay(4.0, 4.0, 1)[:frames]))) == frames
