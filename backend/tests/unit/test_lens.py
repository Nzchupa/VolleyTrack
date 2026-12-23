"""Tests for the lens correction and the fit of the court (cv/lens.py, cv/geometry.py).

DE: Tests für Linsenkorrektur und Anpassung des Feldes.
"""

from __future__ import annotations

import numpy as np
import pytest

from volleytrack.cv.geometry import (
    COURT_POINTS,
    CourtMap,
    fit_court,
    project_court_lines,
    project_points,
    visible_polygon,
)
from volleytrack.cv.lens import Lens

WIDTH, HEIGHT = 1920, 1080
FLOOR = np.array(list(COURT_POINTS.values()))
# Camera behind the near left corner, the whole court in the picture.
# DE: Kamera hinter der nahen linken Ecke, das ganze Feld im Bild.
CORNERS_PX = [(250.0, 700.0), (1100.0, 1010.0), (1560.0, 470.0), (980.0, 430.0)]


def _camera(strength: float) -> CourtMap:
    import cv2

    corners = np.float32([(0, 0), (9, 0), (9, 18), (0, 18)])
    lens = Lens(strength, WIDTH, HEIGHT)
    straight = np.float32(lens.undistort(CORNERS_PX))
    return CourtMap(cv2.getPerspectiveTransform(straight, corners), lens)


def _floor_error_m(found: CourtMap, truth: CourtMap) -> float:
    grid = np.array([(x, y) for x in np.linspace(0, 9, 7) for y in np.linspace(0, 18, 13)])
    return float(np.mean(np.linalg.norm(found.to_court(truth.to_image(grid)) - grid, axis=1)))


@pytest.mark.parametrize("strength", [-0.4, -0.1, 0.0, 0.1])
def test_distort_undoes_undistort(strength: float) -> None:
    lens = Lens(strength, WIDTH, HEIGHT)
    points = np.array([(0.0, 0.0), (960.0, 540.0), (1900.0, 30.0), (400.0, 900.0)])
    np.testing.assert_allclose(lens.distort(lens.undistort(points)), points, atol=1e-6)


def test_wide_lens_is_found_and_corrected() -> None:
    truth = _camera(-0.25)
    clicks = truth.to_image(FLOOR) + np.random.default_rng(0).normal(0, 1.0, (10, 2))
    fit = fit_court(clicks, FLOOR, width=WIDTH, height=HEIGHT)
    assert fit.court.lens is not None
    assert fit.court.lens.strength == pytest.approx(-0.25, abs=0.06)
    without = fit_court(clicks, FLOOR)  # no picture size, so no lens
    assert without.court.lens is None
    assert _floor_error_m(fit.court, truth) < 0.5 * _floor_error_m(without.court, truth)


def test_straight_lens_stays_straight() -> None:
    truth = _camera(0.0)
    clicks = truth.to_image(FLOOR) + np.random.default_rng(1).normal(0, 1.5, (10, 2))
    fit = fit_court(clicks, FLOOR, width=WIDTH, height=HEIGHT)
    assert fit.court.lens is not None and abs(fit.court.lens.strength) < 0.05


def test_four_points_give_the_plain_homography_and_no_error() -> None:
    clicks = _camera(-0.25).to_image(FLOOR[:4])
    fit = fit_court(clicks, FLOOR[:4], width=WIDTH, height=HEIGHT)
    assert fit.court.lens is None
    assert fit.error_m is None
    np.testing.assert_allclose(fit.court.to_court(clicks), FLOOR[:4], atol=1e-6)


def test_shown_error_is_close_to_the_real_one() -> None:
    truth = _camera(-0.15)
    rng = np.random.default_rng(2)
    real, shown = [], []
    for _ in range(20):
        clicks = truth.to_image(FLOOR[:8]) + rng.normal(0, 2.0, (8, 2))
        fit = fit_court(clicks, FLOOR[:8], width=WIDTH, height=HEIGHT)
        real.append(_floor_error_m(fit.court, truth))
        shown.append(fit.error_m)
    assert np.mean(shown) == pytest.approx(np.mean(real), rel=0.5)


def test_misplaced_click_is_named_and_left_out() -> None:
    truth = _camera(-0.2)
    clicks = truth.to_image(FLOOR)
    clicks[5] += (90.0, -40.0)
    fit = fit_court(clicks, FLOOR, width=WIDTH, height=HEIGHT)
    assert [i for i, point in enumerate(fit.points) if not point.used] == [5]
    assert fit.points[5].error_m > 0.5
    assert _floor_error_m(fit.court, truth) < 0.03


def test_lines_follow_the_lens() -> None:
    straight = project_court_lines(_camera(0.0).homography)
    assert all(len(line) == 2 for line in straight)
    bent = np.array(project_court_lines(_camera(-0.3))[2])  # a sideline
    chord = bent[-1] - bent[0]
    offset = bent - bent[0]
    away = (chord[0] * offset[:, 1] - chord[1] * offset[:, 0]) / np.linalg.norm(chord)
    assert np.abs(away).max() > 3.0


def test_visible_polygon_with_lens_holds_the_court() -> None:
    import cv2

    polygon = visible_polygon(_camera(-0.25), WIDTH, HEIGHT)
    for point in [(0.5, 0.5), (8.5, 0.5), (4.5, 9.0), (8.5, 17.5), (0.5, 17.5)]:
        assert cv2.pointPolygonTest(polygon.astype(np.float32), point, False) >= 0


def test_map_without_lens_equals_the_homography() -> None:
    matrix = _camera(0.0).homography
    points = [(300.0, 700.0), (1000.0, 600.0)]
    np.testing.assert_allclose(CourtMap.of(matrix).to_court(points), project_points(matrix, points))
    assert CourtMap.of(matrix).key() == matrix.tolist()
