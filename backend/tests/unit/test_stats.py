"""Tests for cv/stats.py (distance, zones, heatmap).

DE: Tests für cv/stats.py (Distanz, Zonen, Heatmap).
"""

from __future__ import annotations

import pytest

from volleytrack.cv.stats import heatmap, player_stats, zone


def _positions(xs: list[float], ys: list[float], *, fps: float = 25.0) -> list[dict]:
    return [
        {
            "frame_idx": i,
            "t_s": i / fps,
            "track_id": "t",
            "x_m": xs[i],
            "y_m": ys[i],
            "speed_mps": 0.0,
            "visible": True,
            "interpolated": False,
        }
        for i in range(len(xs))
    ]


def test_distance_within_two_percent() -> None:
    n = 10
    stats = player_stats(_positions([float(i) for i in range(n)], [0.0] * n), fps=25.0)
    assert stats["distance_m"] == pytest.approx(9.0, rel=0.02)


def test_zones_correct_for_scripted_points() -> None:
    # Side A (y < 9), facing the net.
    assert zone(0.5, 5.0) == 5  # left-back
    assert zone(0.5, 8.0) == 4  # left-front
    assert zone(4.5, 5.0) == 6  # middle-back
    assert zone(4.5, 8.0) == 3  # middle-front
    assert zone(8.5, 5.0) == 1  # right-back
    assert zone(8.5, 8.0) == 2  # right-front
    # Side B (y > 9) mirrors the x axis.
    assert zone(0.5, 10.0) == 2  # right-front
    assert zone(8.5, 10.0) == 4  # left-front
    assert zone(0.5, 13.0) == 1  # right-back
    assert zone(8.5, 13.0) == 5  # left-back


def test_heatmap_shape_and_normalisation() -> None:
    positions = _positions([4.5, 4.5, 4.5], [9.0, 9.0, 9.0])
    hm = heatmap(positions)
    assert hm.ndim == 2
    assert hm.max() == pytest.approx(1.0, abs=1e-6)
    assert hm.min() >= 0.0
