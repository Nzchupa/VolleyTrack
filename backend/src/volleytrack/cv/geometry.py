"""Court geometry and calibration math (SPEC §5.2).

Pure module: court model, point catalog, homography estimation (RANSAC/DLT), point
projection, reprojection error, visible polygon and projected court-line rendering.
DE: Reines Modul: Spielfeldmodell, Punktkatalog, Homographie (RANSAC/DLT), Projektion,
Reprojektionsfehler, sichtbares Polygon und projizierte Spielfeldlinien.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

from volleytrack.cv.lens import Lens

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
        to_image, _ = cv2.findHomography(court, image, cv2.RANSAC, _outlier_px(image))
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


@dataclass(frozen=True)
class CourtMap:
    """Picture ↔ floor: an optional lens correction, then a homography (pixels → metres).

    DE: Bild ↔ Boden: optionale Linsenkorrektur, dann eine Homographie (Pixel → Meter).
    """

    homography: np.ndarray
    lens: Lens | None = None
    inverse: np.ndarray = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        matrix = np.asarray(self.homography, dtype=np.float64)
        object.__setattr__(self, "homography", matrix)
        object.__setattr__(self, "inverse", np.linalg.inv(matrix))

    @classmethod
    def of(cls, court: Court) -> CourtMap:
        return court if isinstance(court, cls) else cls(np.asarray(court))

    def straighten(self, points_px) -> np.ndarray:
        """Picture pixels → pixels of a lens without distortion (where H is valid)."""
        points = np.asarray(points_px, dtype=np.float64).reshape(-1, 2)
        return self.lens.undistort(points) if self.lens else points

    def bend(self, points) -> np.ndarray:
        """The inverse of ``straighten`` (DE: die Umkehrung von ``straighten``)."""
        return self.lens.distort(points) if self.lens else points

    def to_court(self, points_px) -> np.ndarray:
        return project_points(self.homography, self.straighten(points_px))

    def to_image(self, points_m) -> np.ndarray:
        return self.bend(project_points(self.inverse, points_m))

    def key(self) -> list:
        """What a cached result depends on; unchanged from before for a map without lens.

        DE: Wovon ein zwischengespeichertes Ergebnis abhängt; ohne Linse wie bisher.
        """
        matrix = self.homography.tolist()
        return [matrix, self.lens.strength] if self.lens else matrix


# Everything below takes a plain homography as well: a map without a lens.
# DE: Alles Weitere nimmt auch eine reine Homographie: eine Abbildung ohne Linse.
Court = np.ndarray | CourtMap

# A straight line bent by the lens is drawn with this many points.
# DE: So viele Punkte hat eine von der Linse gekrümmte Linie.
LINE_POINTS = 24

# The lens is fitted from this many points on: 5 leave a single number to check it with.
# DE: Ab so vielen Punkten wird die Linse geschätzt; bei 5 bliebe eine Zahl zur Kontrolle.
MIN_LENS_POINTS = 6
# Expected click error, and how far from "no distortion" a lens may go before the points
# must insist. Chosen on simulated cameras: a straight lens stays straight, a GoPro "Wide"
# is still found from 6 points.
# DE: Erwarteter Klickfehler und wie weit die Linse ohne klaren Beleg von „keine
# Verzeichnung“ abweichen darf; an simulierten Kameras gewählt.
CLICK_SIGMA_SHARE = 1.5 / 1920
LENS_PRIOR = 0.15
# The usual click error counts like this many further measurements in the shown error.
# DE: Der übliche Klickfehler zählt im gezeigten Fehler wie so viele weitere Messungen.
USUAL_CLICK_WEIGHT = 4
LENS_RANGE = (-0.5, 0.15)


@dataclass(frozen=True)
class PointError:
    """How far a clicked point is from where the fitted court puts it."""

    error_px: float
    error_m: float
    used: bool  # False: left out as a misplaced click


@dataclass(frozen=True)
class CourtFit:
    court: CourtMap
    points: list[PointError]
    # Expected position error on the floor; None with 4 points, which always fit exactly.
    # DE: Erwarteter Positionsfehler am Boden; None bei 4 Punkten, die immer exakt passen.
    error_m: float | None

    @property
    def error_px(self) -> float:
        return float(np.mean([point.error_px for point in self.points]))


def _outlier_px(image: np.ndarray) -> float:
    return max(3.0, OUTLIER_SHARE * float(np.hypot(*np.ptp(image, axis=0))))


def fit_court(
    image_points, court_points, *, width: float | None = None, height: float | None = None
) -> CourtFit:
    """Fit the court to clicked points: homography, plus the lens from 6 points on.

    The lens strength is searched on a grid and refined; for every value the homography is
    fitted anew. The cost is the squared pixel error (a misplaced click counts at most the
    outlier threshold) plus a mild pull towards no distortion. Without the picture size
    there is no lens centre, so no lens.
    DE: Feld an geklickte Punkte anpassen: Homographie, ab 6 Punkten auch die Linse. Die
    Linsenstärke wird auf einem Raster gesucht und verfeinert. Kosten: quadrierter
    Pixelfehler (ein Fehlklick zählt höchstens die Schwelle) plus leichter Zug zu „keine
    Verzeichnung“. Ohne Bildgröße kein Linsenzentrum, also keine Linse.
    """
    image = np.asarray(image_points, dtype=np.float64)
    court = np.asarray(court_points, dtype=np.float64)
    best = CourtMap(estimate_homography(image, court))
    limit_px = _outlier_px(image)

    def errors_px(candidate: CourtMap) -> np.ndarray:
        return np.linalg.norm(candidate.to_image(court) - image, axis=1)

    if len(image) >= MIN_LENS_POINTS and width and height:
        sigma_px = CLICK_SIGMA_SHARE * width

        def attempt(strength: float) -> tuple[float, float, CourtMap | None]:
            lens = Lens(strength, width, height)
            try:
                candidate = CourtMap(estimate_homography(lens.undistort(image), court), lens)
            except (ValueError, np.linalg.LinAlgError):
                return np.inf, strength, None
            capped = np.minimum(errors_px(candidate), limit_px) / sigma_px
            return float(capped @ capped) + (strength / LENS_PRIOR) ** 2, strength, candidate

        step = 0.025
        found = min(
            (attempt(x) for x in np.arange(LENS_RANGE[0], LENS_RANGE[1] + step / 2, step)),
            key=lambda result: result[0],
        )
        while step > 0.002:
            step /= 2
            near = [attempt(found[1] - step), found, attempt(found[1] + step)]
            found = min(near, key=lambda result: result[0])
        if found[2] is not None:
            best = found[2]

    error_px = errors_px(best)
    error_m = np.linalg.norm(best.to_court(image) - court, axis=1)
    used = error_px <= limit_px if len(image) > 4 else np.ones(len(image), dtype=bool)
    return CourtFit(
        court=best,
        points=[
            PointError(float(px), float(m), bool(ok))
            for px, m, ok in zip(error_px, error_m, used, strict=True)
        ],
        error_m=_expected_error_m(best, image[used], court[used], width, height),
    )


def _expected_error_m(
    court: CourtMap,
    image: np.ndarray,
    floor: np.ndarray,
    width: float | None,
    height: float | None,
) -> float | None:
    """Typical position error on the visible court, from how well the clicks agree.

    The misfit of the clicks (mixed with the usual click error, since few points say little
    about it) is carried through the fit to a grid on the floor. The misfit in metres at the
    clicks themselves would mislead: a far corner is worth 20 cm per click, but ten points
    together place players much better than that.
    DE: Typischer Positionsfehler auf dem sichtbaren Feld: die Abweichung der Klicks (gemischt
    mit dem üblichen Klickfehler) wird durch die Anpassung auf ein Bodenraster übertragen. Die
    Abweichung an den Klicks selbst wäre irreführend, denn viele Punkte zusammen sind genauer.
    """
    lens = court.lens
    unknowns = 9 if lens else 8
    free = 2 * len(image) - unknowns
    if free <= 0:
        return None
    matrix = court.inverse / court.inverse[2, 2]
    start = np.append(matrix.ravel()[:8], lens.strength if lens else 0.0)

    def show(params: np.ndarray, points: np.ndarray) -> np.ndarray:
        seen = project_points(np.append(params[:8], 1.0).reshape(3, 3), points)
        return Lens(params[8], lens.width, lens.height).distort(seen) if lens else seen

    def slopes(points: np.ndarray) -> np.ndarray:
        """Change of each picture point per parameter → (N, 2, unknowns)."""
        columns = []
        for k in range(unknowns):
            step = np.zeros(9)
            step[k] = 1e-6 * max(abs(start[k]), 1e-3)
            columns.append(
                (show(start + step, points) - show(start - step, points)) / (2 * step[k])
            )
        return np.stack(columns, axis=2)

    # Scaled columns: the parameters differ by many orders of magnitude.
    # DE: Skalierte Spalten: die Parameter unterscheiden sich um Größenordnungen.
    at_clicks = slopes(floor).reshape(-1, unknowns)
    scale = np.linalg.norm(at_clicks, axis=0)
    information = (at_clicks / scale).T @ (at_clicks / scale)
    usual_px = CLICK_SIGMA_SHARE * (width or 1920)
    misfit = float(((show(start, floor) - image) ** 2).sum())
    variance_px = (misfit + USUAL_CLICK_WEIGHT * usual_px**2) / (free + USUAL_CLICK_WEIGHT)
    if lens:
        information[8, 8] += variance_px / (LENS_PRIOR * scale[8]) ** 2
    try:
        covariance = variance_px * np.linalg.inv(information)
    except np.linalg.LinAlgError:
        return None

    grid = np.array(
        [
            (x, y)
            for x in np.linspace(0, COURT_WIDTH_M, 7)
            for y in np.linspace(0, COURT_LENGTH_M, 13)
        ]
    )
    front = _in_front(court, grid)
    grid = grid[front]
    seen = court.to_image(grid)
    if width and height:
        grid = grid[(seen >= 0).all(axis=1) & (seen <= (width, height)).all(axis=1)]
    if not len(grid):
        return None
    moved = slopes(grid) / scale
    step_m = 1e-4
    px_per_m = np.stack(
        [
            (court.to_image(grid + axis) - court.to_image(grid - axis)) / (2 * step_m)
            for axis in (np.array([step_m, 0.0]), np.array([0.0, step_m]))
        ],
        axis=2,
    )
    on_floor = np.linalg.solve(px_per_m, moved)
    variances = np.einsum("nik,kl,nil->n", on_floor, covariance, on_floor)
    return float(np.mean(np.sqrt(np.maximum(variances, 0.0))))


def reprojection_error_px(court: Court, image_points, court_points) -> float:
    """Mean reprojection error in pixels (court points projected back into the image)."""
    image = np.asarray(image_points, dtype=np.float64)
    projected = CourtMap.of(court).to_image(court_points)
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
    homography: Court, image_width: int, image_height: int, margin: float = 0.02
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
    court = CourtMap.of(homography)
    if court.lens:
        # The straightened picture has bent edges: follow them.
        # DE: Das entzerrte Bild hat gebogene Ränder: ihnen folgen.
        share = np.linspace(0.0, 1.0, LINE_POINTS, endpoint=False)[:, None]
        edges = [a + share * (b - a) for a, b in zip(corners, np.roll(corners, -1, 0), strict=True)]
        corners = court.straighten(np.concatenate(edges))
    corners = _clip_below_horizon(court.homography, corners)
    if len(corners) < 3:
        return np.empty((0, 2), dtype=np.float32)
    court_corners = project_points(court.homography, corners).astype(np.float32)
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


def project_court_lines(homography: Court) -> list[list[list[float]]]:
    """Project the court lines to image pixels, one ``[[x, y], …]`` polyline per line.

    A lens bends them, so then a line has many points instead of two.
    DE: Die Spielfeldlinien in Bildpixel projizieren, ein Linienzug je Linie; mit Linse
    gebogen, daher viele Punkte statt zwei.
    """
    court = CourtMap.of(homography)
    share = np.linspace(0.0, 1.0, LINE_POINTS if court.lens else 2)[:, None]
    return [
        court.to_image(np.array(start) + share * (np.array(end) - np.array(start))).tolist()
        for start, end in COURT_LINES
    ]


def render_court_lines(
    homography: Court, image_width: int, image_height: int, thickness: int = 2
) -> np.ndarray:
    """Draw the court lines projected onto the image; returns a single-channel (H, W) uint8 image.

    DE: Die projizierten Spielfeldlinien in ein Bild zeichnen.
    """
    image = np.zeros((image_height, image_width), dtype=np.uint8)
    for line in project_court_lines(homography):
        points = np.round(np.array(line)).astype(np.int32).reshape(-1, 1, 2)
        cv2.polylines(image, [points], False, 255, thickness)
    return image


def _in_front(court: CourtMap, floor: np.ndarray) -> np.ndarray:
    """Mask of court points in front of the camera (DE: Maske der Feldpunkte vor der Kamera)."""
    w = np.column_stack([floor, np.ones(len(floor))]) @ court.inverse[2]
    centre_w = court.inverse[2] @ np.array([COURT_WIDTH_M / 2, NET_Y_M, 1.0])
    return w * np.sign(centre_w) > 0


def _project_floor_in_front(court: CourtMap, floor: np.ndarray) -> np.ndarray | None:
    """Project court points (metres) into the image; None if any lies behind the camera.

    A homography is defined only up to scale, so its sign is arbitrary: "in front" means
    the same sign of w as the court centre, which the calibration shows.
    DE: Feldpunkte ins Bild projizieren; None, wenn einer hinter der Kamera liegt. Das
    Vorzeichen einer Homographie ist beliebig: „vorn“ = gleiches w-Vorzeichen wie die
    Feldmitte.
    """
    return court.to_image(floor) if _in_front(court, floor).all() else None


def far_court_crop(
    homography: Court,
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
    court = CourtMap.of(homography)
    xs = np.linspace(-side_m, COURT_WIDTH_M + side_m, 5)
    ys = np.linspace(NET_Y_M, COURT_LENGTH_M + behind_m, 5)
    floor = np.array([(x, y) for x in xs for y in ys], dtype=np.float64)
    feet = _project_floor_in_front(court, floor)
    if feet is None:
        return None  # part of the far half lies behind the camera
    # Pixels per metre at each point, from a 1 m step along the court width.
    # DE: Pixel pro Meter je Punkt, aus einem 1-m-Schritt entlang der Feldbreite.
    step = court.to_image(floor + np.array([1.0, 0.0])) - feet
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
    homography: Court,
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
    court = CourtMap.of(homography)
    xs = np.linspace(-margin_m, COURT_WIDTH_M + margin_m, 7)
    ys = np.linspace(-margin_m, COURT_LENGTH_M + margin_m, 9)
    floor = np.array([(x, y) for x in xs for y in ys], dtype=np.float64)
    feet = _project_floor_in_front(court, floor)
    if feet is None:
        return None
    scale = np.linalg.norm(court.to_image(floor + np.array([1.0, 0.0])) - feet, axis=1)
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
