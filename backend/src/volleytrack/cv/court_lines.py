"""Find the volleyball court from its painted lines (SPEC §5.2a, D65).

A sports hall has lines of several games on one floor. What tells the volleyball court apart is
its shape (9 × 18 m, attack lines 3 m from the net), one colour, and the net above the centre
line. So: take a picture without the players, find thin painted lines, try which of them could
be sidelines and cross lines of a court seen by a real camera, and keep the camera under which
the whole court and the net fit best. The answer is only a proposal for the owner to confirm.
DE: Volleyballfeld an den gemalten Linien finden. In einer Halle liegen Linien mehrerer Sportarten
auf einem Boden. Das Volleyballfeld verrät sich durch seine Form (9 × 18 m, Angriffslinien 3 m vom
Netz), eine Farbe und das Netz über der Mittellinie. Also: Bild ohne Spieler, dünne Linien suchen,
probieren, welche davon Seiten- und Querlinien eines von einer echten Kamera gesehenen Feldes sein
könnten, und die Kamera behalten, unter der Feld und Netz am besten passen. Das Ergebnis ist nur
ein Vorschlag, den der Besitzer bestätigt.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

import cv2
import numpy as np
from scipy.optimize import least_squares

from volleytrack.cv.geometry import (
    COURT_LENGTH_M,
    COURT_LINES,
    COURT_POINTS,
    COURT_WIDTH_M,
    MIN_LENS_POINTS,
    NET_Y_M,
)

# All pixel sizes below are meant for a picture of this width; others are scaled to it.
# DE: Alle Pixelmaße unten gelten für diese Bildbreite; andere Bilder werden skaliert.
WORK_WIDTH = 1920

# A picture without players: the median over this time around the chosen frame.
# DE: Bild ohne Spieler: Median über diese Zeit um den gewählten Frame.
PICTURE_SPAN_S = 60.0
PICTURE_FRAMES = 25

# From this score on a proposal is shown. Of 72 clips from seven halls the wrong courts scored up
# to 1.45 (all others below 1.2), the right ones 1.33 to 1.9. Better to ask than to mislead.
# DE: Ab dieser Wertung wird ein Vorschlag gezeigt. Bei 72 Clips aus sieben Hallen kamen falsche
# Felder bis 1,45, richtige auf 1,33 bis 1,9. Lieber nachfragen als in die Irre führen.
MIN_SCORE = 1.455
# With corners given by the owner there is much less to confuse.
# DE: Mit vom Besitzer gesetzten Ecken ist viel weniger zu verwechseln.
MIN_SCORE_WITH_HINTS = 0.8

LIGHTNESS_WEIGHT = 0.6  # light changes across a hall more than hue does
MIN_CONTRAST = 3.0
FAINT_CONTRAST = 8.0  # below this the hue of a line cannot be trusted
SAME_HUE = 0.86  # cosine between two contrasts
SAME_COLOUR = 13.0  # distance of two colours
FAINT_HUE = 0.3
FAINT_WEIGHT = 0.75
MAX_LINES = 130

# Guesses that differ less than this are one court; so many different ones are looked at.
# DE: Vermutungen mit kleinerem Unterschied sind ein Feld; so viele werden geprüft.
SAME_COURT_PX = 5.0
MAX_TRIED = 120

NET_HEIGHTS_M = np.arange(2.14, 2.52, 0.06)  # youth to men
NET_BAND_M = 1.0  # top tape to bottom tape


@dataclass(frozen=True)
class CourtProposal:
    """Court points in pixels of the given picture (DE: Feldpunkte in Pixeln des Bildes)."""

    points: dict[str, tuple[float, float]]
    score: float


def still_picture(video_path: Path, *, frame_idx: int, fps: float) -> np.ndarray | None:
    """The hall without moving people: the median of frames around ``frame_idx``.

    DE: Die Halle ohne bewegte Personen: Median der Frames um ``frame_idx``.
    """
    capture = cv2.VideoCapture(str(video_path))
    try:
        total = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        span = round(PICTURE_SPAN_S * fps)
        first = max(0, min(frame_idx - span // 2, total - span))
        last = max(first, min(total, first + span) - 1)
        frames = []
        for index in np.unique(np.linspace(first, last, PICTURE_FRAMES).astype(int)):
            capture.set(cv2.CAP_PROP_POS_FRAMES, int(index))
            ok, frame = capture.read()
            if ok:
                frames.append(frame)
    finally:
        capture.release()
    if not frames:
        return None
    picture = np.empty_like(frames[0])
    # In stripes: the float copy of 25 full frames would take over a gigabyte.
    # DE: Streifenweise: 25 ganze Frames als Gleitkomma bräuchten über ein Gigabyte.
    for y in range(0, len(picture), 90):
        picture[y : y + 90] = np.median([frame[y : y + 90] for frame in frames], axis=0)
    return picture


# --- painted lines ------------------------------------------------------------------------


@dataclass(frozen=True)
class _Ridges:
    """Centre pixels of thin lines (DE: Mittelpixel dünner Linien)."""

    xy: np.ndarray  # (N, 2)
    normal: np.ndarray  # angle across the line, 0 … π
    hue: np.ndarray  # (N, 3) direction of the contrast to the floor beside it, unit length
    colour: np.ndarray  # (N, 3) weighted Lab
    contrast: np.ndarray


@dataclass(frozen=True)
class _Line:
    equation: np.ndarray  # a, b, c with a² + b² = 1
    support: int
    hue: np.ndarray
    colour: np.ndarray
    contrast: float


def _angle_gap(a: np.ndarray, b: np.ndarray | float) -> np.ndarray:
    """Difference of two undirected angles (DE: Unterschied zweier ungerichteter Winkel)."""
    return np.abs((a - b + np.pi / 2) % np.pi - np.pi / 2)


def _find_ridges(picture: np.ndarray) -> _Ridges:
    """Pixels that differ from the floor on both sides, thinned to the middle of the line.

    DE: Pixel, die sich vom Boden auf beiden Seiten abheben, auf die Linienmitte verdünnt.
    """
    lab = cv2.cvtColor(picture.astype(np.float32) / 255, cv2.COLOR_BGR2LAB)
    lab[..., 0] *= LIGHTNESS_WEIGHT
    lab = cv2.GaussianBlur(lab, (0, 0), 0.8)
    height, width = lab.shape[:2]
    pad = 16
    wide = cv2.copyMakeBorder(lab, pad, pad, pad, pad, cv2.BORDER_REPLICATE)

    def moved(dx: int, dy: int) -> np.ndarray:
        return wide[pad + dy : pad + dy + height, pad + dx : pad + dx + width]

    strength = np.zeros((height, width), np.float32)
    contrast = np.zeros_like(lab)
    # Lines are 3 to 25 px wide, so the floor is looked up at three distances.
    # DE: Linien sind 3 bis 25 px breit, daher drei Abstände zum Boden.
    for reach in (4, 8, 14):
        slant = round(reach * np.sqrt(0.5))
        for dx, dy in ((reach, 0), (0, reach), (slant, slant), (slant, -slant)):
            one, other = lab - moved(dx, dy), lab - moved(-dx, -dy)
            size_one, size_other = np.sqrt((one**2).sum(2)), np.sqrt((other**2).sum(2))
            both = np.minimum(size_one, size_other)
            # An edge between two floors has opposite contrasts, a line between them has not.
            # DE: Eine Kante zwischen zwei Böden hat entgegengesetzte Kontraste, eine Linie nicht.
            both[(one * other).sum(2) < -0.3 * size_one * size_other] = 0
            better = both > strength * 1.05
            strength[better] = both[better]
            contrast[better] = ((one + other) / 2)[better]

    smooth = cv2.GaussianBlur(np.minimum(strength, 25), (0, 0), 1.6)
    dx = cv2.Sobel(smooth, cv2.CV_32F, 1, 0, ksize=5)
    dy = cv2.Sobel(smooth, cv2.CV_32F, 0, 1, ksize=5)
    xx = cv2.Sobel(dx, cv2.CV_32F, 1, 0, ksize=5)
    xy = cv2.Sobel(dx, cv2.CV_32F, 0, 1, ksize=5)
    yy = cv2.Sobel(dy, cv2.CV_32F, 0, 1, ksize=5)
    spread = np.sqrt(((xx - yy) / 2) ** 2 + xy**2)
    most, least = (xx + yy) / 2 + spread, (xx + yy) / 2 - spread
    normal = 0.5 * np.arctan2(2 * xy, xx - yy) + np.pi / 2
    step_x, step_y = np.cos(normal).astype(np.float32), np.sin(normal).astype(np.float32)
    grid_x, grid_y = np.meshgrid(
        np.arange(width, dtype=np.float32), np.arange(height, dtype=np.float32)
    )
    ahead = cv2.remap(smooth, grid_x + step_x, grid_y + step_y, cv2.INTER_LINEAR)
    behind = cv2.remap(smooth, grid_x - step_x, grid_y - step_y, cv2.INTER_LINEAR)
    keep = (strength > MIN_CONTRAST) & (-least > 2 * np.abs(most))
    keep &= (smooth >= ahead) & (smooth > behind)
    edge = np.zeros_like(keep)
    edge[6:-6, 6:-6] = True
    ys, xs = np.nonzero(keep & edge)
    picked = contrast[ys, xs]
    size = np.linalg.norm(picked, axis=1)
    return _Ridges(
        xy=np.column_stack([xs, ys]).astype(np.float64),
        normal=normal[ys, xs] % np.pi,
        hue=picked / np.maximum(size, 1e-6)[:, None],
        colour=lab[ys, xs],
        contrast=size,
    )


def _find_lines(ridges: _Ridges, shape: tuple[int, int]) -> list[_Line]:
    """Straight lines of one colour, strongest first (Hough votes, then a fit to the pixels).

    DE: Gerade Linien einer Farbe, stärkste zuerst (Hough-Stimmen, dann Anpassung an Pixel).
    """
    angles, bin_px = 180, 3.0
    reach = float(np.hypot(*shape))
    bins = int(2 * reach / bin_px) + 2
    first = np.round(ridges.normal / np.pi * angles).astype(int)
    votes = []
    for offset in range(-4, 5):
        index = (first + offset) % angles
        rho = ridges.xy[:, 0] * np.cos(index * np.pi / angles)
        rho = rho + ridges.xy[:, 1] * np.sin(index * np.pi / angles)
        votes.append(index * bins + ((rho + reach) / bin_px).astype(int))
    ballots = np.stack(votes, axis=1)
    count = np.bincount(ballots.ravel(), minlength=angles * bins)
    alive = np.ones(len(ridges.xy), dtype=bool)
    lines: list[_Line] = []
    misses = 0
    while len(lines) < MAX_LINES and misses < 150:
        peak = int(count.argmax())
        if count[peak] < 18:
            break
        found = _fit_line(
            ridges,
            np.nonzero(alive)[0],
            angle=(peak // bins) * np.pi / angles,
            rho=(peak % bins + 0.5) * bin_px - reach,
        )
        count[peak] = 0
        if found is None:
            misses += 1
            continue
        line, used = found
        if line.support >= 45:
            lines.append(line)
        else:
            misses += 1
        alive[used] = False
        count -= np.bincount(ballots[used].ravel(), minlength=angles * bins)
        count[peak] = 0
    return lines


def _fit_line(
    ridges: _Ridges, index: np.ndarray, *, angle: float, rho: float
) -> tuple[_Line, np.ndarray] | None:
    xy, normal, hue = ridges.xy[index], ridges.normal[index], ridges.hue[index]
    main = None
    for tolerance_px in (5.0, 3.5, 2.5, 2.5):
        off = np.abs(xy @ (np.cos(angle), np.sin(angle)) - rho)
        near = (off < tolerance_px) & (_angle_gap(normal, angle) < 0.21)
        if near.sum() < 15:
            return None
        hues = hue[near]
        if main is None:
            # Where lines of two games share a stretch, the more frequent colour wins.
            # DE: Teilen sich zwei Spielfelder ein Stück Linie, gewinnt die häufigere Farbe.
            some = hues[:: max(1, len(hues) // 60)]
            main = some[(hues @ some.T > 0.88).sum(0).argmax()]
        else:
            alike = hues[hues @ main > 0.85]
            if not len(alike):
                return None
            main = alike.mean(0)
            main = main / np.linalg.norm(main)
        chosen = xy[near][hues @ main > 0.85]
        if len(chosen) < 15:
            return None
        middle = chosen.mean(0)
        across = np.linalg.svd(chosen - middle, full_matrices=False)[2][1]
        angle = float(np.arctan2(across[1], across[0]) % np.pi)
        rho = float(middle @ (np.cos(angle), np.sin(angle)))
    off = np.abs(xy @ (np.cos(angle), np.sin(angle)) - rho)
    likeness = hue @ main
    faint = ridges.contrast[index] < FAINT_CONTRAST
    used = index[
        (off < 3)
        & (_angle_gap(normal, angle) < 0.25)
        & ((likeness > 0.8) | (faint & (likeness > 0.5)))
    ]
    if not len(used):
        return None
    line = _Line(
        equation=np.array([np.cos(angle), np.sin(angle), -rho]),
        support=len(used),
        hue=main,
        colour=np.median(ridges.colour[used], axis=0),
        contrast=float(np.median(ridges.contrast[used])),
    )
    return line, used


class _Lookup:
    """Nearest line pixel of a given direction for any place in the picture.

    DE: Nächstes Linienpixel einer bestimmten Richtung für jede Stelle im Bild.
    """

    SECTORS = 12

    def __init__(self, ridges: _Ridges, shape: tuple[int, int]) -> None:
        self.ridges = ridges
        self.height, self.width = shape
        distance, nearest = [], []
        for sector in range(self.SECTORS):
            gap = _angle_gap(ridges.normal, sector * np.pi / self.SECTORS)
            members = np.nonzero(gap < np.pi / self.SECTORS * 1.15)[0]
            empty = np.full(shape, 255, np.uint8)
            xs, ys = ridges.xy[members].astype(int).T
            empty[ys, xs] = 0
            d, label = cv2.distanceTransformWithLabels(
                empty, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
            )
            pixel_of = np.zeros(int(label.max()) + 1, dtype=np.int32)
            pixel_of[label[ys, xs]] = members
            distance.append(d)
            nearest.append(pixel_of[label])
        self._distance, self._nearest = np.stack(distance), np.stack(nearest)

    def __call__(
        self, xy: np.ndarray, normal: np.ndarray, valid: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """For points (…, 2): inside the picture, distance in px, index of the pixel."""
        x, y = np.round(xy[..., 0]), np.round(xy[..., 1])
        inside = valid & (x >= 4) & (y >= 4) & (x < self.width - 4) & (y < self.height - 4)
        col, row = np.where(inside, x, 0).astype(int), np.where(inside, y, 0).astype(int)
        sector = np.round(normal / (np.pi / self.SECTORS)).astype(int) % self.SECTORS
        return inside, self._distance[sector, row, col], self._nearest[sector, row, col]


# --- cameras ------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Cameras:
    """N cameras with square pixels and the lens centre in the middle of the picture.

    World: x across the court, y along it, z up. ``turn`` maps it to camera axes (right, down,
    forward), ``shift`` is the court's origin there.
    DE: N Kameras mit quadratischen Pixeln und Linsenzentrum in der Bildmitte. Welt: x quer,
    y längs, z hoch. ``turn`` führt in Kameraachsen (rechts, unten, vorn).
    """

    focal: np.ndarray  # (N,) px
    turn: np.ndarray  # (N, 3, 3)
    shift: np.ndarray  # (N, 3)
    lens: np.ndarray  # (N,) strength, see ``cv/lens.py``
    width: int
    height: int

    def __len__(self) -> int:
        return len(self.focal)

    def __getitem__(self, index) -> _Cameras:
        index = np.atleast_1d(index)
        return _Cameras(
            self.focal[index],
            self.turn[index],
            self.shift[index],
            self.lens[index],
            self.width,
            self.height,
        )

    @property
    def places(self) -> np.ndarray:
        """Where the cameras stand, in metres (N, 3) (DE: Standorte der Kameras)."""
        return -np.einsum("nji,nj->ni", self.turn, self.shift)

    def project(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(M, 3) metres → (N, M, 2) pixels and whether each is in front of the camera."""
        seen = np.einsum("nij,mj->nmi", self.turn, points) + self.shift[:, None]
        front = seen[..., 2] > 0.3
        plane = seen[..., :2] / np.where(front, seen[..., 2], 1.0)[..., None]
        plane = plane * self.focal[:, None, None]
        radius = np.hypot(self.width, self.height) / 2
        r2 = ((plane / radius) ** 2).sum(-1, keepdims=True)
        root = np.sqrt(np.maximum(1 - 4 * self.lens[:, None, None] * r2, 0))
        return plane * 2 / (1 + root) + (self.width / 2, self.height / 2), front

    def look(
        self, lookup: _Lookup, points: np.ndarray, along: np.ndarray
    ) -> tuple[np.ndarray, ...]:
        """What lies at court points: inside, distance px, pixel index, normal, px per metre."""
        here, front = self.project(points)
        next_to, front_too = self.project(points + 0.05 * along)
        step = next_to - here
        normal = (np.arctan2(step[..., 1], step[..., 0]) + np.pi / 2) % np.pi
        inside, distance, pixel = lookup(here, normal, front & front_too)
        return inside, distance, pixel, normal, np.linalg.norm(step, axis=-1) / 0.05

    @classmethod
    def of_homographies(
        cls, to_image: np.ndarray, width: int, height: int
    ) -> tuple[_Cameras, np.ndarray]:
        """Cameras closest to homographies (N, 3, 3) court → picture, and how badly they fit.

        A real camera leaves only the focal length open: the two court directions must come out
        perpendicular and equally long. DE: Bei einer echten Kamera ist nur die Brennweite
        offen: Beide Feldrichtungen müssen senkrecht und gleich lang herauskommen.
        """
        matrix = np.array([[1, 0, -width / 2], [0, 1, -height / 2], [0, 0, 1.0]]) @ to_image
        front = np.sign(matrix[:, 2] @ np.array([COURT_WIDTH_M / 2, NET_Y_M, 1]))
        matrix = matrix * front[:, None, None]
        misfit, focal = np.full(len(matrix), np.inf), np.ones(len(matrix))
        for candidate in np.geomspace(0.35, 3.5, 24) * width:
            shrink = np.array([1 / candidate, 1 / candidate, 1])
            right, far = matrix[:, :, 0] * shrink, matrix[:, :, 1] * shrink
            size_r, size_f = np.linalg.norm(right, axis=1), np.linalg.norm(far, axis=1)
            error = ((right * far).sum(1) / (size_r * size_f)) ** 2
            error = np.sqrt(error + np.log(size_r / size_f) ** 2)
            better = error < misfit
            misfit[better], focal[better] = error[better], candidate
        matrix[:, :2] /= focal[:, None, None]
        size = np.linalg.norm(matrix[:, :, :2], axis=1).mean(1)
        matrix /= size[:, None, None]
        right = matrix[:, :, 0] / np.linalg.norm(matrix[:, :, 0], axis=1, keepdims=True)
        far = matrix[:, :, 1] - (matrix[:, :, 1] * right).sum(1, keepdims=True) * right
        far /= np.linalg.norm(far, axis=1, keepdims=True)
        turn = np.stack([right, far, np.cross(right, far)], axis=2)
        return cls(focal, turn, matrix[:, :, 2], np.zeros(len(focal)), width, height), misfit

    @classmethod
    def join(cls, parts: list[_Cameras]) -> _Cameras:
        return cls(
            *(
                np.concatenate([getattr(part, name) for part in parts])
                for name in ("focal", "turn", "shift", "lens")
            ),
            parts[0].width,
            parts[0].height,
        )

    def plausible(self) -> np.ndarray:
        """Held upright, 1–14 m high and within a hall's length (DE: aufrecht und in der Halle)."""
        up, place = self.turn[:, :, 2], self.places
        roll = np.abs(np.arctan2(up[:, 0], -up[:, 1]))
        return (
            (roll < 0.25)
            & (place[:, 2] > 1.0)
            & (place[:, 2] < 14)
            & (np.abs(place[:, 0] - COURT_WIDTH_M / 2) < 30)
            & (np.abs(place[:, 1] - NET_Y_M) < 40)
        )

    def from_near_side(self) -> _Cameras:
        """The same single camera with y = 0 on its own side of the net.

        A court looks the same from both ends. DE: Dieselbe Kamera mit y = 0 auf ihrer Seite des
        Netzes; ein Feld sieht von beiden Enden gleich aus.
        """
        if self.places[0, 1] <= NET_Y_M:
            return self
        centre = np.array([COURT_WIDTH_M, COURT_LENGTH_M, 0])
        return _Cameras(
            self.focal,
            self.turn @ np.diag([-1.0, -1.0, 1.0]),
            self.shift + self.turn @ centre,
            self.lens,
            self.width,
            self.height,
        )


# --- the court and the net as points to look at -------------------------------------------


def _on_lines() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Points every 30 cm on the court lines, their direction and line number."""
    points, along, number = [], [], []
    for index, (start, end) in enumerate(COURT_LINES):
        a, b = np.array([*start, 0.0]), np.array([*end, 0.0])
        length = float(np.linalg.norm(b - a))
        steps = (np.arange(int(length / 0.3)) + 0.5) / int(length / 0.3)
        points.append(a + steps[:, None] * (b - a))
        along.append(np.tile((b - a) / length, (len(steps), 1)))
        number.append(np.full(len(steps), index))
    return np.concatenate(points), np.concatenate(along), np.concatenate(number)


def _past_corners() -> tuple[np.ndarray, np.ndarray]:
    """Where the lines would go on past the border: volleyball lines end there.

    First the border itself past the corners, then the attack lines past the sidelines, where
    some halls paint short dashes. DE: Wo die Linien über die Begrenzung hinausgingen:
    Volleyballlinien enden dort. Zuerst die Begrenzung hinter den Ecken, dann die
    Angriffslinien hinter den Seitenlinien, wo manche Hallen kurze Striche malen.
    """
    points, along = [], []
    for d in np.arange(0.6, 2.6, 0.3):
        for x in (0.0, COURT_WIDTH_M):
            points += [(x, -d, 0.0), (x, COURT_LENGTH_M + d, 0.0)]
            along += [(0.0, 1.0, 0.0)] * 2
        for y in (0.0, COURT_LENGTH_M):
            points += [(-d, y, 0.0), (COURT_WIDTH_M + d, y, 0.0)]
            along += [(1.0, 0.0, 0.0)] * 2
    for d in np.arange(0.6, 2.6, 0.3):
        for y in (6.0, 12.0):
            points += [(-d, y, 0.0), (COURT_WIDTH_M + d, y, 0.0)]
            along += [(1.0, 0.0, 0.0)] * 2
    return np.array(points), np.array(along)


_LINE_XYZ, _LINE_ALONG, _LINE_NO = _on_lines()
_PAST_XYZ, _PAST_ALONG = _past_corners()
_ALL_XYZ = np.concatenate([_LINE_XYZ, _PAST_XYZ])
_ALL_ALONG = np.concatenate([_LINE_ALONG, _PAST_ALONG])
# The border may lie between two floor colours; the three lines inside never do.
# DE: Die Begrenzung kann zwischen zwei Bodenfarben liegen, die drei inneren Linien nie.
_INNER = np.array([0 < start[1] == end[1] < COURT_LENGTH_M for start, end in COURT_LINES])
_IS_INNER = _INNER[_LINE_NO]

_NET_X = np.linspace(0.15, 8.85, 40)
_NET_PAST_X = np.concatenate([np.linspace(-3, -1, 8), np.linspace(10, 12, 8)])
_NET_SIDE_Z = np.linspace(-0.92, -0.08, 8)


def _net_scores(lookup: _Lookup, cameras: _Cameras, tolerance_px: float) -> np.ndarray:
    """How well a bright net tape stands above the centre line, 0 to about 1.1 per camera.

    Top and bottom tape, the vertical bands above the sidelines, and nothing bright going on
    past the posts. DE: Wie gut ein helles Netz über der Mittellinie steht: obere und untere
    Kante, senkrechte Bänder über den Seitenlinien und nichts Helles jenseits der Pfosten.
    """
    m, sides = len(_NET_X), len(_NET_SIDE_Z)
    past = len(_NET_PAST_X)
    x = np.concatenate([_NET_X, _NET_X, _NET_PAST_X, np.zeros(sides), np.full(sides, 9.0)])
    along = np.zeros((len(x), 3))
    along[: 2 * m + past, 0] = 1
    along[2 * m + past :, 2] = 1
    best = np.zeros(len(cameras))
    for top_m in NET_HEIGHTS_M:
        z = np.concatenate(
            [
                np.full(m, top_m),
                np.full(m, top_m - NET_BAND_M),
                np.full(past, top_m),
                top_m + _NET_SIDE_Z,
                top_m + _NET_SIDE_Z,
            ]
        )
        points = np.column_stack([x, np.full(len(x), NET_Y_M), z])
        inside, distance, pixel, _, px_per_m = cameras.look(lookup, points, along)
        bright = inside & (lookup.ridges.hue[pixel, 0] > 0.45)
        hit = bright & (distance < tolerance_px)
        seen_top = inside[:, :m].sum(1)
        top = hit[:, :m].sum(1) / np.maximum(seen_top, 1)
        bottom = hit[:, m : 2 * m].sum(1) / np.maximum(inside[:, m : 2 * m].sum(1), 15)
        beyond = slice(2 * m, 2 * m + past)
        out = hit[:, beyond].sum(1) / np.maximum(inside[:, beyond].sum(1), 6)
        # The bands hang a little inside or outside the sidelines.
        # DE: Die Bänder hängen etwas innerhalb oder außerhalb der Seitenlinien.
        near_side = bright & (distance < np.maximum(tolerance_px, 0.12 * px_per_m[:, :1]))
        left = near_side[:, 2 * m + past : 2 * m + past + sides].mean(1)
        right = near_side[:, 2 * m + past + sides :].mean(1)
        band = (np.minimum(1, left / 0.7) + np.minimum(1, right / 0.7)) / 2
        score = 0.55 * top + 0.25 * bottom + 0.3 * band - 0.5 * out
        ends, _ = cameras.project(points[[0, m - 1]])
        wide = np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1) > 0.1 * lookup.width
        best = np.maximum(best, np.where((seen_top >= 15) & wide, score, 0))
    return best


def _same_paint(ridges: _Ridges, pixel: np.ndarray, sample: np.ndarray) -> tuple:
    """The most common paint among ``sample`` and how well each of ``pixel`` matches it (0–1).

    DE: Die häufigste Farbe in ``sample`` und wie gut jedes ``pixel`` dazu passt.
    """
    sample = sample[:: 1 + len(sample) // 60]  # enough to know the colour
    hues, colours = ridges.hue[sample], ridges.colour[sample]
    alike = hues @ hues.T > SAME_HUE
    alike |= ((colours[:, None] - colours[None]) ** 2).sum(2) < SAME_COLOUR**2
    main = int((alike * np.minimum(ridges.contrast[sample], 15)[:, None]).sum(0).argmax())
    hue = hues[hues @ hues[main] > SAME_HUE].mean(0)
    hue = hue / np.linalg.norm(hue)
    colour = np.median(colours[alike[main]], axis=0)
    likeness = ridges.hue[pixel] @ hue
    same = likeness > SAME_HUE - 0.02
    same |= (((ridges.colour[pixel] - colour) ** 2).sum(-1) < SAME_COLOUR**2) & (likeness > 0)
    # Far or worn lines fade to grey: they may count, but not fully.
    # DE: Ferne oder abgenutzte Linien verblassen zu Grau: sie zählen, aber nicht voll.
    faint = (ridges.contrast[pixel] < FAINT_CONTRAST) & (likeness > FAINT_HUE)
    return hue, colour, np.where(same, 1.0, np.where(faint, FAINT_WEIGHT, 0.0))


def _paint_match(ridges: _Ridges, pixel: np.ndarray, hit: np.ndarray) -> np.ndarray:
    """Match of all court samples with one paint, border and inner lines on their own floor."""
    sample = np.nonzero(hit)[0]
    _, _, match = _same_paint(ridges, pixel, pixel[sample])
    inner = _IS_INNER[sample]
    if inner.sum() < 8 or (~inner).sum() < 8:
        return match
    border_hue, border_colour, apart = _same_paint(ridges, pixel, pixel[sample[~inner]])
    inside = np.nonzero(_IS_INNER)[0]
    inner_hue, inner_colour, matched = _same_paint(ridges, pixel[inside], pixel[sample[inner]])
    likeness = float(border_hue @ inner_hue)
    if likeness < 0.25:
        return match
    apart[inside] = matched
    if likeness < SAME_HUE and np.linalg.norm(border_colour - inner_colour) > SAME_COLOUR:
        apart *= 0.85
    return apart if apart[sample].sum() > match[sample].sum() else match


@dataclass(frozen=True)
class _Evidence:
    score: float  # lines only, without the net
    supported: np.ndarray  # per court sample: painted line found
    pixel: np.ndarray
    normal: np.ndarray


def _line_evidence(lookup: _Lookup, camera: _Cameras, tolerance_px: float) -> _Evidence | None:
    """How much of the court of one camera is painted on the floor.

    DE: Wie viel vom Feld einer Kamera auf den Boden gemalt ist.
    """
    looked = camera.look(lookup, _ALL_XYZ, _ALL_ALONG)
    inside, distance, pixel, normal, px_per_m = (values[0] for values in looked)
    count = len(_LINE_XYZ)
    hit = inside & (distance < tolerance_px)
    if inside[:count].sum() < 25 or hit[:count].sum() < 10:
        return None
    good = hit * _paint_match(lookup.ridges, pixel, hit[:count])
    # Far lines are short in the picture and easily hidden, so they weigh less.
    # DE: Ferne Linien sind im Bild kurz und leicht verdeckt, daher zählen sie weniger.
    weight = np.sqrt(np.minimum(px_per_m[:count], 60)) * inside[:count]
    found = total = 0.0
    for number in range(len(COURT_LINES)):
        mine = (_LINE_NO == number) & inside[:count]
        if mine.sum() >= 4:
            size = weight[mine].sum()
            share = (weight[mine] * good[:count][mine]).sum() / size
            found += size * min(1.0, share / 0.8)
            total += size
    if not total:
        return None
    border_end = count + 8 * len(np.arange(0.6, 2.6, 0.3))
    past = good[count:border_end].sum() / max(6, inside[count:border_end].sum())
    past_attack = good[border_end:].sum() / max(6, inside[border_end:].sum())
    unseen = max(0.0, 0.6 - inside[:count].mean())
    return _Evidence(
        score=float(found / total - 0.35 * past - 0.1 * past_attack - 0.25 * unseen),
        supported=good[:count] > 0,
        pixel=pixel[:count],
        normal=normal[:count],
    )


# --- guesses ------------------------------------------------------------------------------

# Which two cross lines a pair may be; the mirrored pairs give the same court.
# DE: Welche zwei Querlinien ein Paar sein kann; gespiegelte Paare ergeben dasselbe Feld.
_CROSS_Y = (0.0, 6.0, 9.0, 12.0, 18.0)
_CROSS_PAIRS: list[tuple[float, float]] = []
for _a, _b in combinations(_CROSS_Y, 2):
    for _pair in ((_a, _b), (_b, _a)):
        if (18 - _pair[0], 18 - _pair[1]) not in _CROSS_PAIRS:
            _CROSS_PAIRS.append(_pair)


def _paint_groups(lines: list[_Line]) -> list[np.ndarray]:
    """Lines that may be the same paint, one group per line (DE: Linien gleicher Farbe)."""
    hue = np.stack([line.hue for line in lines])
    colour = np.stack([line.colour for line in lines])
    support = np.array([line.support for line in lines])
    faint = np.array([line.contrast < FAINT_CONTRAST for line in lines])
    likeness = hue @ hue.T
    same = likeness > 0.88
    same |= ((colour[:, None] - colour[None]) ** 2).sum(2) < SAME_COLOUR**2
    groups = {}
    for i in range(len(lines)):
        group = np.nonzero(same[i])[0]
        group = group[np.argsort(-support[group])][:14]
        if not faint[i]:
            pale = np.nonzero(faint & ~same[i] & (likeness[i] > FAINT_HUE))[0]
            group = np.concatenate([group, pale[np.argsort(-support[pale])][:7]])
        if len(group) >= 3:
            groups[tuple(sorted(group))] = np.sort(group)
    return list(groups.values())


def _homographies(corners: np.ndarray, y_one: float, y_two: float) -> np.ndarray:
    """Court → picture from the pixels (N, 4, 2) of (0, y₁), (9, y₁), (0, y₂), (9, y₂)."""
    count = len(corners)
    left, right = np.zeros((count, 8, 8)), np.zeros((count, 8))
    floor = ((0, y_one), (COURT_WIDTH_M, y_one), (0, y_two), (COURT_WIDTH_M, y_two))
    for i, (x_m, y_m) in enumerate(floor):
        for axis in (0, 1):
            seen, row = corners[:, i, axis], 2 * i + axis
            left[:, row, 3 * axis : 3 * axis + 3] = (x_m, y_m, 1)
            left[:, row, 6], left[:, row, 7] = -x_m * seen, -y_m * seen
            right[:, row] = seen
    solvable = np.abs(np.linalg.det(left)) > 1e-9
    solution = np.linalg.solve(left[solvable], right[solvable][..., None])[..., 0]
    ones = np.ones((len(solution), 1))
    return np.concatenate([solution, ones], axis=1).reshape(-1, 3, 3)


def _guess_from_four_lines(
    lines: list[_Line], groups: list[np.ndarray], width: int, height: int
) -> list[_Cameras]:
    """Two sidelines and two cross lines give a court; only real cameras are kept.

    DE: Zwei Seiten- und zwei Querlinien ergeben ein Feld; nur echte Kameras bleiben.
    """
    chosen = []
    for group in groups:
        if len(group) < 4:
            continue
        pairs = np.array(list(combinations(group, 2)))
        one, two = np.divmod(np.arange(len(pairs) ** 2), len(pairs))
        four = np.concatenate([pairs[one], pairs[two]], axis=1)
        chosen.append(four[(four[:, :2, None] != four[:, None, 2:]).all((1, 2))])
    if not chosen:
        return []
    four = np.unique(np.concatenate(chosen), axis=0)
    equation = np.stack([line.equation for line in lines])

    def crossing(a: int, b: int) -> np.ndarray:
        point = np.cross(equation[four[:, a]], equation[four[:, b]])
        return point[:, :2] / np.where(np.abs(point[:, 2:]) < 1e-6, 1e-6, point[:, 2:])

    corners = np.stack([crossing(0, 2), crossing(1, 2), crossing(0, 3), crossing(1, 3)], axis=1)
    x, y = corners[..., 0], corners[..., 1]
    in_view = (x > -0.3 * width) & (x < 1.3 * width) & (y > -0.05 * height) & (y < 1.5 * height)
    across = ((corners[:, 1] - corners[:, 0]) * (corners[:, 3] - corners[:, 2])).sum(1) > 0
    deep = ((corners[:, 2] - corners[:, 0]) * (corners[:, 3] - corners[:, 1])).sum(1) > 0
    corners = corners[(np.abs(corners) < 6000).all((1, 2)) & (in_view.sum(1) >= 2) & across & deep]
    guesses = []
    for y_one, y_two in _CROSS_PAIRS:
        for order in ([0, 1, 2, 3], [1, 0, 3, 2]):
            placed = corners[:, order]
            right = placed[:, 1] - placed[:, 0]
            far = (placed[:, 2] - placed[:, 0]) * np.sign(y_two - y_one)
            unmirrored = right[:, 0] * far[:, 1] - right[:, 1] * far[:, 0] < 0
            matrices = _homographies(placed[unmirrored], y_one, y_two)
            if len(matrices):
                cameras, misfit = _Cameras.of_homographies(matrices, width, height)
                guesses.append(cameras[np.nonzero((misfit < 0.12) & cameras.plausible())[0]])
    return guesses


def _guess_from_net(
    lines: np.ndarray, triples: np.ndarray, net: np.ndarray | None, width: int, height: int,
    cross_y: tuple[float, ...] = (0.0, 6.0, 12.0, 18.0),
) -> list[_Cameras]:  # fmt: skip
    """Two sidelines and one cross line, for every focal length under which a net tape fits.

    Three lines and a focal length fix the camera, so its net can be compared with the bright
    lines of the picture. Without ``net`` every camera is kept.
    DE: Zwei Seitenlinien und eine Querlinie, für jede Brennweite, unter der eine Netzkante
    passt. Drei Linien und eine Brennweite legen die Kamera fest; ihr Netz lässt sich dann mit
    den hellen Linien im Bild vergleichen. Ohne ``net`` bleibt jede Kamera.
    """
    centred = lines.copy()
    centred[:, 2] += lines[:, 0] * width / 2 + lines[:, 1] * height / 2
    side_a, side_b, cross = (centred[triples[:, k]] for k in range(3))
    vanish = np.cross(side_a, side_b)
    at_a, at_b = np.cross(side_a, cross), np.cross(side_b, cross)
    ok = (np.abs(at_a[:, 2]) > 1e-3) & (np.abs(at_b[:, 2]) > 1e-3)
    at_a = at_a / np.where(ok, at_a[:, 2], 1)[:, None]
    at_b = at_b / np.where(ok, at_b[:, 2], 1)[:, None]
    ok &= (np.abs(at_a[:, :2]) < 3 * width).all(1) & (np.abs(at_b[:, :2]) < 3 * width).all(1)
    ok &= np.linalg.norm(at_a - at_b, axis=1) > 0.08 * width
    swap = (at_a[:, 0] > at_b[:, 0])[:, None]
    left, right = np.where(swap, at_b, at_a)[ok], np.where(swap, at_a, at_b)[ok]
    vanish = vanish[ok]
    if net is not None:
        net = net.copy()
        net[:, 2] += net[:, 0] * width / 2 + net[:, 1] * height / 2

    guesses = []
    for focal in np.geomspace(0.38, 3.2, 40) * width:
        shrink = np.array([1 / focal, 1 / focal, 1])
        far = vanish * shrink
        far /= np.linalg.norm(far, axis=1, keepdims=True)
        far *= np.where(far[:, 2:] >= 0, 1, -1)
        ray_l, ray_r = left * shrink, right * shrink
        across = np.cross(far, np.cross(ray_l, ray_r))
        across /= np.maximum(np.linalg.norm(across, axis=1, keepdims=True), 1e-9)
        # Depths of both crossings from "9 m apart along ``across``", least squares.
        # DE: Tiefen beider Schnittpunkte aus „9 m Abstand entlang ``across``“.
        rr, ll, lr = (ray_r**2).sum(1), (ray_l**2).sum(1), (ray_l * ray_r).sum(1)
        want_l, want_r = -9 * (ray_l * across).sum(1), 9 * (ray_r * across).sum(1)
        det = ll * rr - lr**2
        safe = np.where(np.abs(det) > 1e-9, det, 1)
        depth_l = (rr * want_l + lr * want_r) / safe
        depth_r = (ll * want_r + lr * want_l) / safe
        sign = np.where(depth_l + depth_r < 0, -1.0, 1.0)
        across, depth_l, depth_r = across * sign[:, None], depth_l * sign, depth_r * sign
        real = (np.abs(det) > 1e-9) & (depth_l > 0) & (depth_r > 0)
        turn = np.stack([across, far, np.cross(across, far)], axis=2)
        for y_m in cross_y:
            shift = depth_l[:, None] * ray_l - y_m * far
            size = len(shift)
            cameras = _Cameras(np.full(size, focal), turn, shift, np.zeros(size), width, height)
            keep = real & cameras.plausible() & (cameras.places[:, 1] < NET_Y_M + 0.5)
            cameras = cameras[np.nonzero(keep)[0]]
            if net is not None and len(cameras):
                tape = np.array([[0, NET_Y_M, 2.4], [COURT_WIDTH_M, NET_Y_M, 2.4]])
                ends, front = cameras.project(tape)
                wide = np.linalg.norm(ends[:, 1] - ends[:, 0], axis=1) > 0.1 * width
                ends = np.concatenate(
                    [ends - (width / 2, height / 2), np.ones((len(ends), 2, 1))], axis=2
                )
                off = np.abs(ends @ net.T).max(1).min(1)
                cameras = cameras[np.nonzero(front.all(1) & wide & (off < 14))[0]]
            if len(cameras):
                guesses.append(cameras)
    return guesses


def _quick_scores(lookup: _Lookup, cameras: _Cameras) -> np.ndarray:
    """Share of the court with any line under it, colours ignored (DE: grobe Vorauswahl)."""
    scores = np.zeros(len(cameras))
    for start in range(0, len(cameras), 4000):
        part = cameras[np.arange(start, min(start + 4000, len(cameras)))]
        inside, distance, _, _, px_per_m = part.look(lookup, _LINE_XYZ[::2], _LINE_ALONG[::2])
        weight = np.sqrt(np.minimum(px_per_m, 60)) * inside
        share = ((distance < 9) * weight).sum(1) / np.maximum(weight.sum(1), 1e-6)
        scores[start : start + 4000] = share - 0.25 * np.maximum(0, 0.6 - inside.mean(1))
    return scores


# --- from guesses to the court ------------------------------------------------------------


def _refine(
    lookup: _Lookup, camera: _Cameras, held: tuple[np.ndarray, np.ndarray] | None
) -> _Cameras | None:
    """Fit pose, focal length and lens of one camera to the painted pixels it hits.

    ``held``: court points (M, 3) the owner has clicked and their pixels.
    DE: Lage, Brennweite und Linse einer Kamera an die getroffenen Linienpixel anpassen.
    ``held``: vom Besitzer geklickte Feldpunkte und ihre Pixel.
    """
    width, height = camera.width, camera.height

    def unpack(x: np.ndarray) -> _Cameras:
        return _Cameras(
            np.exp(x[6:7]) * width,
            cv2.Rodrigues(x[:3])[0][None],
            x[None, 3:6] * 10,
            x[7:8],
            width,
            height,
        )

    for tolerance_px in (9.0, 6.0, 4.0, 4.0):
        evidence = _line_evidence(lookup, camera, tolerance_px)
        if evidence is None or evidence.supported.sum() < 20:
            return None
        good = evidence.supported
        target = lookup.ridges.xy[evidence.pixel[good]]
        across = np.column_stack([np.cos(evidence.normal[good]), np.sin(evidence.normal[good])])
        places = _LINE_XYZ[good]

        def misses(x: np.ndarray, places=places, target=target, across=across) -> np.ndarray:
            now = unpack(x)
            parts = [
                ((now.project(places)[0][0] - target) * across).sum(1),
                # A mild pull towards no distortion (DE: leichter Zug zu „keine Verzeichnung“).
                x[7:8] / 0.04,
            ]
            if held is not None:
                parts.append((now.project(held[0])[0][0] - held[1]).ravel())
            return np.concatenate(parts)

        start = np.concatenate(
            [
                cv2.Rodrigues(camera.turn[0])[0].ravel(),
                camera.shift[0] / 10,
                np.log(camera.focal / width),
                camera.lens,
            ]
        )
        try:
            solved = least_squares(misses, start, loss="soft_l1", f_scale=1.5, max_nfev=12).x
        except (ValueError, np.linalg.LinAlgError):
            return None
        solved[7] = np.clip(solved[7], -0.35, 0.1)
        camera = unpack(solved)
        if not 0.25 * width < camera.focal[0] < 6 * width:
            return None
    return camera if camera.plausible()[0] else None


def _measured_points(
    lookup: _Lookup, camera: _Cameras
) -> tuple[dict[str, tuple[float, float]], set[str]]:
    """The named court points, each read from the paint next to it where there is some.

    Also the names of those with too little paint around, which only follow from the rest.
    DE: Dazu die Namen der Punkte mit zu wenig Farbe daneben, die nur aus dem Rest folgen.

    The paint on both lines through a point corrects what the camera model says. So the points
    are measured one by one, and the accuracy shown for them means something.
    DE: Die benannten Feldpunkte, jeder an der Farbe daneben abgelesen, wo es welche gibt. So
    ist jeder Punkt einzeln gemessen, und die dafür gezeigte Genauigkeit sagt etwas aus.
    """
    evidence = _line_evidence(lookup, camera, 4.0)
    names = list(COURT_POINTS)
    floor = np.array([[*COURT_POINTS[name], 0.0] for name in names])
    seen, front = camera.project(floor)
    points: dict[str, tuple[float, float]] = {}
    derived: set[str] = set()
    modelled = camera.project(_LINE_XYZ)[0][0]
    for name, place, pixel, visible in zip(names, floor, seen[0], front[0], strict=True):
        if not visible:
            continue
        corrections = []
        for number, (start, end) in enumerate(COURT_LINES):
            axis = 1 if start[0] == end[0] else 0
            if place[1 - axis] != start[1 - axis] or evidence is None:
                continue
            near = (_LINE_NO == number) & evidence.supported
            near &= np.abs(_LINE_XYZ[:, axis] - place[axis]) < 3.0
            if near.sum() >= 5:
                normal = evidence.normal[near]
                across = np.column_stack([np.cos(normal), np.sin(normal)])
                off = lookup.ridges.xy[evidence.pixel[near]] - modelled[near]
                direction = across.mean(0) / np.linalg.norm(across.mean(0))
                corrections.append((direction, float(np.median((off * across).sum(1)))))
        measured = False
        if len(corrections) == 2:
            matrix = np.stack([direction for direction, _ in corrections])
            measured = abs(np.linalg.det(matrix)) > 0.15
            if measured:
                pixel = pixel + np.linalg.solve(matrix, [shift for _, shift in corrections])
        if 0 <= pixel[0] < camera.width and 0 <= pixel[1] < camera.height:
            points[name] = (float(pixel[0]), float(pixel[1]))
            if not measured:
                derived.add(name)
    return points, derived


def _provable_points(
    points: dict[str, tuple[float, float]], derived: set[str], hints: Mapping[str, object]
) -> dict[str, tuple[float, float]] | None:
    """The points to propose, so that the accuracy shown for them is not better than the truth.

    Points that only follow from the camera always agree with each other. With enough points read
    from the paint they are left out. Otherwise exactly four are proposed, the widest apart: with
    four the page says that the accuracy is unknown.
    DE: Die vorzuschlagenden Punkte, so dass die gezeigte Genauigkeit nicht zu gut ausfällt. Punkte,
    die nur aus der Kamera folgen, passen immer zueinander. Gibt es genug an der Farbe abgelesene,
    entfallen sie. Sonst genau vier, möglichst weit auseinander: bei vier sagt die Seite, dass die
    Genauigkeit unbekannt ist.
    """
    measured = {name: pixel for name, pixel in points.items() if name not in derived}
    if len(measured) >= MIN_LENS_POINTS:
        return measured
    best: tuple[float, tuple[str, ...]] | None = None
    for names in combinations(points, 4):
        if not set(hints) <= set(names):
            continue
        sides = [
            [COURT_POINTS[name][1] for name in names if COURT_POINTS[name][0] == x]
            for x in (0.0, COURT_WIDTH_M)
        ]
        if len(sides[0]) != 2:  # three on one line fix no court
            continue
        spread = sum(max(side) - min(side) for side in sides)
        if best is None or spread > best[0]:
            best = (spread, names)
    return {name: points[name] for name in best[1]} if best else None


def _guesses(
    lookup: _Lookup, lines: list[_Line], hints: Mapping[str, tuple[float, float]]
) -> tuple[_Cameras, np.ndarray] | None:
    """Cameras worth a closer look and how well a net fits each.

    DE: Kameras, die eine genauere Prüfung lohnen, und wie gut je ein Netz passt.
    """
    width, height = lookup.width, lookup.height
    equation = np.stack([line.equation for line in lines])
    net = equation[[line.hue[0] > 0.45 for line in lines]]
    groups = _paint_groups(lines)
    families = []
    triples = {
        (a, b, c)
        for group in groups
        for a, b in combinations(group, 2)
        for c in group
        if c not in (a, b)
    }
    if len(net) and triples:
        families.append(_guess_from_net(equation, np.array(sorted(triples)), net, width, height))
    families.append(_guess_from_four_lines(lines, groups, width, height))
    families.append(_guess_from_hints(equation, hints, width, height))

    kept, rough = [], []
    for family in families:
        family = [part for part in family if len(part)]
        if not family:
            continue
        cameras = _Cameras.join(family)
        if hints:
            cameras = cameras[_near_hints(cameras, hints, 0.03 * width)]
        if len(cameras):
            quick = _quick_scores(lookup, cameras)
            top = np.argsort(-quick)[:1500]
            cameras, quick = cameras[top], quick[top]
            net_score = _net_scores(lookup, cameras, 14.0)
            top = np.argsort(-quick - net_score)[:500]
            kept.append(cameras[top])
            rough.append(net_score[top])
    return (_Cameras.join(kept), np.concatenate(rough)) if kept else None


def _guess_from_hints(
    equation: np.ndarray, hints: Mapping[str, tuple[float, float]], width: int, height: int
) -> list[_Cameras]:
    """Two clicked ends of a cross line, and any line through each as its sideline.

    DE: Zwei geklickte Enden einer Querlinie und je eine beliebige Linie dadurch als Seitenlinie.
    """
    guesses = []
    for y_m in _CROSS_Y:
        ends = {
            COURT_POINTS[name][0]: np.array([*pixel, 1.0])
            for name, pixel in hints.items()
            if COURT_POINTS[name][1] == y_m
        }
        if len(ends) < 2:
            continue
        cross = np.cross(ends[0.0], ends[COURT_WIDTH_M])
        cross /= np.linalg.norm(cross[:2])
        through = [np.nonzero(np.abs(equation @ ends[x]) < 10)[0] for x in (0.0, COURT_WIDTH_M)]
        triples = np.array(
            [(a, b, len(equation)) for a in through[0] for b in through[1] if a != b]
        )
        if len(triples):
            known = np.vstack([equation, cross])
            guesses += _guess_from_net(known, triples, None, width, height, (y_m,))
    return guesses


def _near_hints(
    cameras: _Cameras, hints: Mapping[str, tuple[float, float]], limit_px: float
) -> np.ndarray:
    floor = np.array([[*COURT_POINTS[name], 0.0] for name in hints])
    seen, front = cameras.project(floor)
    off = np.linalg.norm(seen - np.array(list(hints.values())), axis=2)
    return np.nonzero((front & (off < limit_px)).all(1))[0]


def find_court(
    picture: np.ndarray, hints: Mapping[str, tuple[float, float]] | None = None
) -> CourtProposal | None:
    """Propose the court points of a picture, or None when nothing fits well enough.

    ``picture``: BGR, best without people (``still_picture``). ``hints``: points the owner has
    already placed (pixels); the court must go through them.
    DE: Feldpunkte eines Bildes vorschlagen oder None, wenn nichts gut genug passt. ``hints``:
    bereits gesetzte Punkte des Besitzers; das Feld muss durch sie gehen.
    """
    scale = WORK_WIDTH / picture.shape[1]
    if scale != 1:
        size = (WORK_WIDTH, round(picture.shape[0] * scale))
        picture = cv2.resize(
            picture, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC
        )
    hints = {name: (x * scale, y * scale) for name, (x, y) in (hints or {}).items()}
    shape = picture.shape[:2]
    ridges = _find_ridges(picture)
    if len(ridges.xy) < 100:
        return None
    lines = _find_lines(ridges, shape)
    if len(lines) < 3:
        return None
    lookup = _Lookup(ridges, shape)
    guesses = _guesses(lookup, lines, hints)
    if guesses is None:
        return None
    cameras, first = guesses
    for i in range(len(cameras)):
        evidence = _line_evidence(lookup, cameras[i], 9.0)
        first[i] += evidence.score if evidence else -9
    marks = np.array([[0, 6, 0], [COURT_WIDTH_M, 6, 0], [0, 18, 0], [COURT_WIDTH_M, 9, 0.0]])
    outlines = cameras.project(marks)[0]
    held = None
    if hints:
        held = (
            np.array([[*COURT_POINTS[name], 0.0] for name in hints]),
            np.array(list(hints.values())),
        )
    tried: list[np.ndarray] = []
    best: tuple[float, _Cameras] | None = None
    for i in np.argsort(-first):
        if any(np.abs(outlines[i] - other).max() < SAME_COURT_PX for other in tried):
            continue
        tried.append(outlines[i])
        if len(tried) > MAX_TRIED:
            break
        camera = _refine(lookup, cameras[i], held)
        evidence = _line_evidence(lookup, camera, 4.0) if camera else None
        if camera is None or evidence is None:
            continue
        score = evidence.score + float(_net_scores(lookup, camera, 6.0)[0])
        if best is None or score > best[0]:
            best = (score, camera)
    if best is None or best[0] < (MIN_SCORE_WITH_HINTS if hints else MIN_SCORE):
        return None
    camera = best[1] if hints else best[1].from_near_side()
    points, derived = _measured_points(lookup, camera)
    points = _provable_points({**points, **hints}, derived - set(hints), hints)
    if points is None:
        return None
    return CourtProposal(
        points={name: (x / scale, y / scale) for name, (x, y) in points.items()},
        score=best[0],
    )
