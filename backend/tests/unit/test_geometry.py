"""Tests for cv/geometry.py.

DE: Tests für cv/geometry.py.
"""

from __future__ import annotations

import cv2
import numpy as np

from volleytrack.cv.geometry import (
    COURT_POINTS,
    estimate_homography,
    project_points,
    render_court_lines,
    reprojection_error_px,
    visible_polygon,
)


def _perspective_homography() -> tuple[np.ndarray, np.ndarray]:
    """A known court→image perspective transform and its image→court inverse."""
    src = np.float32([(0, 0), (9, 0), (9, 18), (0, 18)])
    dst = np.float32([(100, 350), (540, 320), (600, 60), (60, 40)])
    court_to_image = cv2.getPerspectiveTransform(src, dst)
    return court_to_image, np.linalg.inv(court_to_image)


def test_point_catalog_has_ten_named_points() -> None:
    assert len(COURT_POINTS) == 10
    assert COURT_POINTS["corner_bl"] == (0.0, 0.0)
    assert COURT_POINTS["corner_tr"] == (9.0, 18.0)
    assert COURT_POINTS["center_l"] == (0.0, 9.0)


def test_estimate_homography_exact_four_points() -> None:
    image = np.float32([[0, 0], [9, 0], [9, 18], [0, 18]])
    court = np.float32([[0, 0], [9, 0], [9, 18], [0, 18]])
    homography = estimate_homography(image, court)
    np.testing.assert_allclose(homography, np.eye(3), atol=1e-6)


def test_homography_recovered_within_half_pixel() -> None:
    court_to_image, _ = _perspective_homography()
    court = np.float32(list(COURT_POINTS.values()))
    image = project_points(court_to_image, court)

    rng = np.random.default_rng(0)
    noisy = image + rng.normal(0, 0.1, image.shape)

    homography = estimate_homography(noisy, court)
    assert reprojection_error_px(homography, noisy, court) < 0.5

    # Recovered image→court mapping round-trips back to the court coordinates.
    np.testing.assert_allclose(project_points(homography, noisy), court, atol=0.01)


def test_visible_polygon_clipped_to_extended_court() -> None:
    _, image_to_court = _perspective_homography()
    polygon = visible_polygon(image_to_court, 640, 360)
    assert len(polygon) >= 3
    assert (polygon[:, 0] >= -4.01).all() and (polygon[:, 0] <= 13.01).all()
    assert (polygon[:, 1] >= -8.01).all() and (polygon[:, 1] <= 26.01).all()


def test_render_court_lines_draws_image() -> None:
    _, image_to_court = _perspective_homography()
    image = render_court_lines(image_to_court, 640, 360)
    assert image.shape == (360, 640)
    assert image.max() == 255
    assert image.sum() > 0


def test_far_court_crop_covers_far_half_with_head_room() -> None:
    from volleytrack.cv.geometry import estimate_homography, far_court_crop, project_points

    # Camera behind the near end line: the far half is small and high in the image.
    # DE: Kamera hinter der vorderen Grundlinie: hintere Hälfte klein und weit oben.
    image = [(300, 1000), (1620, 1000), (1320, 520), (600, 520)]
    court = [(0, 0), (9, 0), (9, 18), (0, 18)]
    h = estimate_homography(image, court)
    crop = far_court_crop(h, 1920, 1080)
    assert crop is not None
    x1, y1, x2, y2 = crop
    inv = np.linalg.inv(h)
    for corner in project_points(inv, [(0, 9), (9, 9), (0, 18), (9, 18)]):
        assert x1 <= corner[0] <= x2 and y1 <= corner[1] <= y2
    net_left = project_points(inv, [(0, 9)])[0]
    assert y1 < net_left[1] - 100  # room for a standing player's head
    assert (x2 - x1) * (y2 - y1) < 0.5 * 1920 * 1080


def test_far_court_crop_none_when_far_half_fills_the_frame() -> None:
    from volleytrack.cv.geometry import estimate_homography, far_court_crop

    image = [(0, 1080), (1920, 1080), (1920, 0), (0, 0)]
    h = estimate_homography(image, [(0, 9), (9, 9), (9, 18), (0, 18)])
    assert far_court_crop(h, 1920, 1080) is None


def test_court_volume_polygon_reaches_above_the_court() -> None:
    import cv2

    from volleytrack.cv.geometry import court_volume_polygon, estimate_homography

    # Distant camera from the stands: the court is small in the middle of the frame.
    # DE: Entfernte Kamera von der Tribüne: das Feld ist klein in der Bildmitte.
    image = [(700, 800), (1220, 800), (1100, 500), (820, 500)]
    h = estimate_homography(image, [(0, 0), (9, 0), (9, 18), (0, 18)])
    polygon = court_volume_polygon(h, 1920, 1080)
    assert polygon is not None
    contour = polygon.reshape(-1, 1, 2)
    assert cv2.pointPolygonTest(contour, (960.0, 350.0), False) >= 0  # high over the net
    assert cv2.pointPolygonTest(contour, (960.0, 700.0), False) >= 0  # on the court
    assert cv2.pointPolygonTest(contour, (100.0, 1000.0), False) < 0  # far beside it


def test_far_court_crop_ignores_the_homography_sign() -> None:
    from volleytrack.cv.geometry import estimate_homography, far_court_crop

    image = [(300, 1000), (1620, 1000), (1320, 520), (600, 520)]
    h = estimate_homography(image, [(0, 0), (9, 0), (9, 18), (0, 18)])
    assert far_court_crop(-h, 1920, 1080) == far_court_crop(h, 1920, 1080) is not None
