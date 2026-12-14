"""Court geometry and calibration math (SPEC §5.2).

Pure module: court model, point catalog, homography estimation (RANSAC/DLT), point
projection, reprojection error, visible polygon and projected court-line rendering.
DE: Reines Modul: Spielfeldmodell, Punktkatalog, Homographie (RANSAC/DLT), Projektion,
Reprojektionsfehler, sichtbares Polygon und projizierte Spielfeldlinien.
"""

from __future__ import annotations

import cv2
import numpy as np

# Court model: 9 m across (x), 18 m along (y), net at y = 9.
COURT_WIDTH_M = 9.0
COURT_LENGTH_M = 18.0
NET_Y_M = 9.0

# Extended court used to clip the visible polygon (SPEC §5.2).
EXTENDED_COURT = (-4.0, 13.0, -8.0, 26.0)  # x_min, x_max, y_min, y_max

# Named court points in metres (x_m, y_m). "top" = y 18 side, "bottom" = y 0 side.
# Net-post floor points are intentionally not included (posts stand off-court, SPEC §5.2).
COURT_POINTS: dict[str, tuple[float, float]] = {
    "corner_tl": (0.0, 18.0),
    "corner_tr": (9.0, 18.0),
    "corner_bl": (0.0, 0.0),
    "corner_br": (9.0, 0.0),
    "attack_tl": (0.0, 12.0),
    "attack_tr": (9.0, 12.0),
    "attack_bl": (0.0, 6.0),
    "attack_br": (9.0, 6.0),
    "center_l": (0.0, 9.0),
    "center_r": (9.0, 9.0),
}

# Court line segments in metres, for projected-line rendering.
COURT_LINES: list[tuple[tuple[float, float], tuple[float, float]]] = [
    ((0.0, 0.0), (9.0, 0.0)),
    ((0.0, 18.0), (9.0, 18.0)),
    ((0.0, 0.0), (0.0, 18.0)),
    ((9.0, 0.0), (9.0, 18.0)),
    ((0.0, 9.0), (9.0, 9.0)),
    ((0.0, 6.0), (9.0, 6.0)),
    ((0.0, 12.0), (9.0, 12.0)),
]


def estimate_homography(image_points, court_points) -> np.ndarray:
    """Estimate the homography mapping image pixels → court metres.

    Uses RANSAC (threshold 3.0 px) for ≥ 5 points, plain DLT for exactly 4 (SPEC §5.2).
    DE: Homographie Bild-Pixel → Spielfeld-Meter schätzen.
    """
    image = np.asarray(image_points, dtype=np.float64)
    court = np.asarray(court_points, dtype=np.float64)
    if image.shape[0] < 4 or court.shape[0] < 4 or image.shape != court.shape:
        raise ValueError("need at least 4 matching image/court points of equal count")
    if image.shape[0] == 4:
        homography, _ = cv2.findHomography(image, court, method=0)
    else:
        homography, _ = cv2.findHomography(image, court, cv2.RANSAC, 3.0)
    if homography is None:
        raise ValueError("homography estimation failed")
    return homography


def project_points(homography: np.ndarray, points) -> np.ndarray:
    """Project N×2 points by a 3×3 homography (cv2 convention: dst = H @ src)."""
    pts = np.asarray(points, dtype=np.float64)
    homogeneous = np.column_stack([pts, np.ones(len(pts))])
    projected = homogeneous @ homography.T
    return projected[:, :2] / projected[:, 2:3]


def reprojection_error_px(homography: np.ndarray, image_points, court_points) -> float:
    """Mean reprojection error in pixels (court points projected back into the image)."""
    image = np.asarray(image_points, dtype=np.float64)
    court = np.asarray(court_points, dtype=np.float64)
    projected = project_points(np.linalg.inv(homography), court)
    return float(np.mean(np.linalg.norm(projected - image, axis=1)))


def visible_polygon(
    homography: np.ndarray, image_width: int, image_height: int, margin: float = 0.02
) -> np.ndarray:
    """Visible area in court metres: the image rectangle (shrunk by ``margin``) projected
    through H⁻¹ and clipped to the extended court. Returns an (N, 2) polygon.
    DE: Sichtbarer Bereich in Metern: das (um ``margin`` verkleinerte) Bildrechteck durch H⁻¹
    projiziert und auf das erweiterte Spielfeld beschnitten.
    """
    x0, y0 = margin * image_width, margin * image_height
    x1, y1 = (1 - margin) * image_width, (1 - margin) * image_height
    corners = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float64)
    court_corners = project_points(homography, corners).astype(np.float32)
    court_corners = cv2.convexHull(court_corners).reshape(-1, 2)

    rect = np.array(
        [
            [EXTENDED_COURT[0], EXTENDED_COURT[2]],
            [EXTENDED_COURT[1], EXTENDED_COURT[2]],
            [EXTENDED_COURT[1], EXTENDED_COURT[3]],
            [EXTENDED_COURT[0], EXTENDED_COURT[3]],
        ],
        dtype=np.float32,
    )
    _, intersection = cv2.intersectConvexConvex(court_corners, rect)
    if intersection is None:
        return np.empty((0, 2), dtype=np.float32)
    return np.asarray(intersection, dtype=np.float32).reshape(-1, 2)


def project_court_lines(homography: np.ndarray) -> list[list[list[float]]]:
    """Project the court line segments to image pixels.

    Returns ``[[[x1, y1], [x2, y2]], …]`` for the calibration preview.
    DE: Die Spielfeldlinien-Segmente in Bildpixel projizieren.
    """
    inv = np.linalg.inv(homography)
    lines: list[list[list[float]]] = []
    for (x1, y1), (x2, y2) in COURT_LINES:
        p1 = project_points(inv, [(x1, y1)])[0]
        p2 = project_points(inv, [(x2, y2)])[0]
        lines.append([[float(p1[0]), float(p1[1])], [float(p2[0]), float(p2[1])]])
    return lines


def render_court_lines(
    homography: np.ndarray, image_width: int, image_height: int, thickness: int = 2
) -> np.ndarray:
    """Draw the court lines projected onto the image; returns a single-channel (H, W) uint8 image.

    DE: Die projizierten Spielfeldlinien in ein Bild zeichnen.
    """
    image = np.zeros((image_height, image_width), dtype=np.uint8)
    inv = np.linalg.inv(homography)
    for (x1, y1), (x2, y2) in COURT_LINES:
        p1 = project_points(inv, [(x1, y1)])[0]
        p2 = project_points(inv, [(x2, y2)])[0]
        cv2.line(
            image,
            (int(round(p1[0])), int(round(p1[1]))),
            (int(round(p2[0])), int(round(p2[1]))),
            255,
            thickness,
        )
    return image
