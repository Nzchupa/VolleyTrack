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


def test_visible_polygon_with_horizon_inside_frame_covers_court() -> None:
    """Corner camera that sees the far wall: the floor horizon lies inside the frame.

    Regression: projecting the raw frame corners across the horizon gave a polygon off the
    court, so every position was marked invisible and all stats were zero.
    DE: Eckkamera mit sichtbarer Rückwand: der Boden-Horizont liegt im Bild. Regression:
    die rohen Bildecken ergaben ein Polygon neben dem Feld, alle Statistiken waren null.
    """
    from volleytrack.cv.geometry import estimate_homography, project_points

    image = [(181.1, 661.4), (838.6, 1005.5), (720.0, 538.8), (1378.0, 605.7)]
    court = [(0, 0), (9, 0), (0, 6), (9, 6)]
    h = estimate_homography(image, court)
    # The horizon (w = 0) crosses the frame between top and bottom.
    # DE: Der Horizont (w = 0) schneidet das Bild zwischen oben und unten.
    w_top = h[2] @ np.array([960.0, 0.0, 1.0])
    w_bottom = h[2] @ np.array([960.0, 1080.0, 1.0])
    assert np.sign(w_top) != np.sign(w_bottom)

    polygon = visible_polygon(h, 1920, 1080)
    assert len(polygon) >= 3
    for x_m, y_m in [(1.0, 1.0), (4.5, 4.5), (8.0, 8.5), (4.5, 12.0), (4.5, 16.0)]:
        assert cv2.pointPolygonTest(polygon.astype(np.float32), (x_m, y_m), False) >= 0
    # Frame bottom corners still project into the polygon.
    # DE: Die unteren Bildecken liegen weiterhin im Polygon.
    bottom = project_points(h, [[1200.0, 1050.0]])[0]
    assert cv2.pointPolygonTest(polygon.astype(np.float32), tuple(map(float, bottom)), False) >= 0


def test_one_misplaced_click_does_not_bend_the_court() -> None:
    # Regression: the outlier threshold was 3 metres instead of pixels, so a point clicked
    # 60 px off moved the whole court.
    # DE: Regression: die Schwelle galt in Metern statt Pixeln.
    to_image = np.array([[60.0, 12.0, 300.0], [2.0, 14.0, 200.0], [0.0004, 0.012, 1.0]])
    court = np.array([(0, 0), (9, 0), (0, 18), (9, 18), (0, 9), (9, 9), (0, 6), (9, 6)], float)
    image = project_points(to_image, court)
    image[6] += (60.0, 25.0)
    homography = estimate_homography(image, court)
    good = [0, 1, 2, 3, 4, 5, 7]
    np.testing.assert_allclose(project_points(homography, image[good]), court[good], atol=0.05)
