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


# A click this far off (share of the court's size in the picture) is a mistake; less is
# normal for a wide lens, which bends the lines.
# DE: Ein Klick so weit daneben (Anteil der Feldgröße im Bild) ist ein Fehler; weniger ist
# bei Weitwinkel normal, weil er Linien krümmt.
OUTLIER_SHARE = 0.01


def _inverse(homography: np.ndarray | None) -> np.ndarray | None:
    if homography is None or abs(np.linalg.det(homography)) < 1e-12:
        return None
    inverse = np.linalg.inv(homography)
    return inverse / inverse[2, 2] if inverse[2, 2] else inverse


def estimate_homography(image_points, court_points) -> np.ndarray:
    """Estimate the homography mapping image pixels → court metres.

    Exactly 4 points fit exactly. With more, RANSAC drops a point clicked in the wrong
    place and the rest is fitted together (SPEC §5.2). The fit runs court → image, so the
    threshold is in pixels: metres would let a click metres off the line pass.
    DE: Homographie Bild-Pixel → Spielfeld-Meter schätzen. Ab 5 Punkten verwirft RANSAC
    falsch gesetzte Punkte. Geschätzt wird Feld → Bild, damit die Schwelle in Pixeln gilt:
    in Metern ginge ein um Meter falscher Klick durch.
    """
    image = np.asarray(image_points, dtype=np.float64)
    court = np.asarray(court_points, dtype=np.float64)
    if image.shape[0] < 4 or court.shape[0] < 4 or image.shape != court.shape:
        raise ValueError("need at least 4 matching image/court points of equal count")
    if image.shape[0] == 4:
        homography, _ = cv2.findHomography(image, court, method=0)
    else:
        threshold_px = max(3.0, OUTLIER_SHARE * float(np.hypot(*np.ptp(image, axis=0))))
        to_image, _ = cv2.findHomography(court, image, cv2.RANSAC, threshold_px)
        homography = _inverse(to_image)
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


def _clip_below_horizon(homography: np.ndarray, polygon: np.ndarray) -> np.ndarray:
    """Clip an image polygon to the floor side of the homography's horizon line.

    The floor side is where w = H[2] · (x, y, 1) has the sign it has at the court centre.
    A small margin keeps points away from the horizon, where metres explode.
    DE: Ein Bildpolygon auf die Bodenseite der Horizontlinie beschneiden. Bodenseite = w hat
    dasselbe Vorzeichen wie in der Feldmitte; ein kleiner Abstand vermeidet riesige Meterwerte.
    """
    centre = project_points(np.linalg.inv(homography), [[COURT_WIDTH_M / 2, NET_Y_M]])[0]
    row = homography[2]
    sign = 1.0 if row @ np.array([centre[0], centre[1], 1.0]) >= 0 else -1.0

    def w(point: np.ndarray) -> float:
        return float(sign * (row @ np.array([point[0], point[1], 1.0])))

    w_values = [w(p) for p in polygon]
    eps = max(1e-9, 0.02 * max(w_values + [0.0]))
    clipped: list[np.ndarray] = []
    for i, current in enumerate(polygon):
        nxt = polygon[(i + 1) % len(polygon)]
        w_cur, w_nxt = w_values[i] - eps, w_values[(i + 1) % len(polygon)] - eps
        if w_cur >= 0:
            clipped.append(current)
        if (w_cur >= 0) != (w_nxt >= 0):
            t = w_cur / (w_cur - w_nxt)
            clipped.append(current + t * (nxt - current))
    return np.asarray(clipped, dtype=np.float64).reshape(-1, 2)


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
    # A camera that sees the far wall or the ceiling has the floor's horizon inside the
    # frame. Pixels above it have no floor point (w flips sign), so projecting the raw
    # corners gave a garbage hull and every position ended up "not visible".
    # DE: Sieht die Kamera Wand oder Decke, liegt der Boden-Horizont im Bild. Pixel darüber
    # haben keinen Bodenpunkt (w wechselt das Vorzeichen); rohe Ecken ergaben Unsinn.
    corners = _clip_below_horizon(homography, corners)
    if len(corners) < 3:
        return np.empty((0, 2), dtype=np.float32)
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


def _project_floor_in_front(inv: np.ndarray, floor: np.ndarray) -> np.ndarray | None:
    """Project court points (metres) into the image; None if any lies behind the camera.

    A homography is defined only up to scale, so its sign is arbitrary: "in front" means
    the same sign of w as the court centre, which the calibration shows.
    DE: Feldpunkte ins Bild projizieren; None, wenn einer hinter der Kamera liegt. Das
    Vorzeichen einer Homographie ist beliebig: „vorn“ = gleiches w-Vorzeichen wie die
    Feldmitte.
    """
    homogeneous = np.column_stack([floor, np.ones(len(floor))]) @ inv.T
    centre_w = (inv @ np.array([COURT_WIDTH_M / 2, NET_Y_M, 1.0]))[2]
    if centre_w == 0 or np.any(homogeneous[:, 2] * np.sign(centre_w) <= 0):
        return None
    return homogeneous[:, :2] / homogeneous[:, 2:3]


def far_court_crop(
    homography: np.ndarray,
    image_width: int,
    image_height: int,
    *,
    side_m: float = 1.0,
    behind_m: float = 4.0,
    person_m: float = 2.6,
    margin_px: int = 16,
    max_area_share: float = 0.5,
) -> tuple[int, int, int, int] | None:
    """Image rectangle (x1, y1, x2, y2) around the far half (y > 9 m) and the people on it.

    The far half plus ``side_m`` at the sides and ``behind_m`` behind the far end line is
    projected into the image; every floor point is raised by ``person_m`` (a jumping
    player), using the local horizontal metre scale as the vertical one. Returns None when
    the far half is not in front of the camera, too small, or takes more than
    ``max_area_share`` of the frame (a crop then gains too little resolution).
    DE: Bildrechteck um die hintere Hälfte (y > 9 m) samt Spielern. Bodenpunkte werden um
    ``person_m`` angehoben (horizontaler Meter-Maßstab als vertikaler). None, wenn die
    Hälfte nicht vor der Kamera liegt, zu klein ist oder zu viel vom Bild einnimmt.
    """
    inv = np.linalg.inv(homography)
    xs = np.linspace(-side_m, COURT_WIDTH_M + side_m, 5)
    ys = np.linspace(NET_Y_M, COURT_LENGTH_M + behind_m, 5)
    floor = np.array([(x, y) for x in xs for y in ys], dtype=np.float64)
    feet = _project_floor_in_front(inv, floor)
    if feet is None:
        return None  # part of the far half lies behind the camera
    # Pixels per metre at each point, from a 1 m step along the court width.
    # DE: Pixel pro Meter je Punkt, aus einem 1-m-Schritt entlang der Feldbreite.
    step = project_points(inv, floor + np.array([1.0, 0.0])) - feet
    scale = np.linalg.norm(step, axis=1)
    heads_y = feet[:, 1] - person_m * scale
    x1 = max(0, int(np.floor(feet[:, 0].min())) - margin_px)
    x2 = min(image_width, int(np.ceil(feet[:, 0].max())) + margin_px)
    y1 = max(0, int(np.floor(heads_y.min())) - margin_px)
    y2 = min(image_height, int(np.ceil(feet[:, 1].max())) + margin_px)
    if x2 - x1 < 32 or y2 - y1 < 32:
        return None
    if (x2 - x1) * (y2 - y1) > max_area_share * image_width * image_height:
        return None
    return x1, y1, x2, y2


def court_volume_polygon(
    homography: np.ndarray,
    image_width: int,
    image_height: int,
    *,
    margin_m: float = 3.0,
    height_m: float = 7.0,
) -> np.ndarray | None:
    """Image polygon (N, 2) of the space above the court where the ball in play can be.

    The court plus ``margin_m`` on every side is projected into the image and every floor
    point is also raised by ``height_m`` (horizontal metre scale used vertically); the
    polygon is the convex hull of both, clipped to the frame. None if part of that floor
    lies behind the camera.
    DE: Bildpolygon des Raums über dem Feld, in dem der Ball im Spiel sein kann: Feld
    + ``margin_m`` projiziert, jeder Bodenpunkt zusätzlich um ``height_m`` angehoben;
    konvexe Hülle, auf das Bild beschnitten.
    """
    inv = np.linalg.inv(homography)
    xs = np.linspace(-margin_m, COURT_WIDTH_M + margin_m, 7)
    ys = np.linspace(-margin_m, COURT_LENGTH_M + margin_m, 9)
    floor = np.array([(x, y) for x in xs for y in ys], dtype=np.float64)
    feet = _project_floor_in_front(inv, floor)
    if feet is None:
        return None
    scale = np.linalg.norm(project_points(inv, floor + np.array([1.0, 0.0])) - feet, axis=1)
    raised = feet - np.column_stack([np.zeros(len(feet)), height_m * scale])
    hull = cv2.convexHull(np.vstack([feet, raised]).astype(np.float32)).reshape(-1, 2)
    frame = np.array(
        [[0, 0], [image_width, 0], [image_width, image_height], [0, image_height]],
        dtype=np.float32,
    )
    _, clipped = cv2.intersectConvexConvex(hull, frame)
    if clipped is None or len(clipped) < 3:
        return None
    return np.asarray(clipped, dtype=np.float32).reshape(-1, 2)
