"""The ball's flight in metres from one camera (SPEC §5.8b).

One picture says nothing about how far away the ball is, but a flight does: between two
touches only gravity acts on it, and gravity is the same in every hall. The camera's place
follows from the calibration of the floor. Every flight is then a small linear fit, and the
moments where one flight cannot go on as the next are the touches.
DE: Der Ballflug in Metern aus einer Kamera. Ein Bild sagt nicht, wie weit der Ball weg ist,
ein Flug schon: zwischen zwei Berührungen wirkt nur die Schwerkraft. Der Ort der Kamera folgt
aus der Bodenkalibrierung. Jeder Flug ist eine kleine lineare Anpassung; wo ein Flug nicht
als der nächste weitergehen kann, wurde der Ball berührt.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, Court, CourtMap

GRAVITY_MPS2 = 9.81


@dataclass(frozen=True)
class Camera:
    """Projection of court metres (x, y as on the floor, z up) to straightened pixels.

    DE: Projektion von Feldmetern (x, y wie am Boden, z nach oben) in entzerrte Pixel.
    """

    matrix: np.ndarray  # 3 × 4
    centre: np.ndarray  # x, y, z in metres
    error_px: float

    def project(self, points_m) -> np.ndarray:
        points = np.asarray(points_m, dtype=np.float64).reshape(-1, 3)
        out = np.column_stack([points, np.ones(len(points))]) @ self.matrix.T
        return out[:, :2] / out[:, 2:]

    def depth(self, points_m) -> np.ndarray:
        """Distance along the view axis in metres (DE: Abstand entlang der Blickachse)."""
        points = np.asarray(points_m, dtype=np.float64).reshape(-1, 3)
        return np.column_stack([points, np.ones(len(points))]) @ self.matrix[2]

    def at_height(self, pixel, z_m: float) -> np.ndarray:
        """Where the ray through a pixel is ``z_m`` high (DE: Ort des Sehstrahls in Höhe z)."""
        # Two equations, linear in x and y once the height is known.
        rows = self.matrix[:2] - np.asarray(pixel, dtype=np.float64)[:, None] * self.matrix[2]
        x_m, y_m = np.linalg.solve(rows[:, :2], -(rows[:, 2] * z_m + rows[:, 3]))
        return np.array([x_m, y_m, z_m])


# A calibration that no real camera could have made fits worse than this share of the width.
# DE: Eine Kalibrierung, die keine echte Kamera haben kann, passt schlechter als dieser Anteil.
MAX_CAMERA_ERROR_SHARE = 0.015
CAMERA_HEIGHT_RANGE_M = (0.3, 25.0)


def camera_from_court(court: Court, width: float, height: float) -> Camera | None:
    """Where the camera stands and its focal length, from the floor calibration alone.

    Square pixels and the optical axis in the picture centre leave one unknown, the focal
    length: it is searched, and for every value the pose is fitted to the court's points.
    None when no camera fits (a cropped picture, a bad calibration).
    DE: Standort und Brennweite allein aus der Bodenkalibrierung. Bei quadratischen Pixeln
    und optischer Achse in der Bildmitte bleibt nur die Brennweite unbekannt: sie wird
    gesucht, die Lage je Wert angepasst. None, wenn keine Kamera passt.
    """
    mapping = CourtMap.of(court)
    xs, ys = np.meshgrid(np.linspace(0, COURT_WIDTH_M, 4), np.linspace(0, COURT_LENGTH_M, 7))
    floor = np.column_stack([xs.ravel(), ys.ravel()])
    homogeneous = np.column_stack([floor, np.ones(len(floor))]) @ mapping.inverse.T
    ahead = homogeneous[:, 2] * np.sign(homogeneous[:, 2].sum()) > 0
    pixels = homogeneous[:, :2] / homogeneous[:, 2:]
    # Points far outside the picture would rule the fit without anybody having clicked there.
    # DE: Punkte weit außerhalb des Bildes würden die Anpassung sonst beherrschen.
    near = (np.abs(pixels - [width / 2, height / 2]) <= [width, height]).all(axis=1)
    use = ahead & near
    if use.sum() < 6:
        return None
    model = np.column_stack([floor[use], np.zeros(use.sum())])
    seen = pixels[use]

    def pose(focal: float) -> tuple[float, np.ndarray, np.ndarray]:
        k = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1.0]])
        try:
            ok, rvec, tvec = cv2.solvePnP(model, seen, k, None, flags=cv2.SOLVEPNP_IPPE)
        except cv2.error:
            return np.inf, k, np.zeros((3, 4))
        if not ok:
            return np.inf, k, np.zeros((3, 4))
        # On a perfect fit the refinement can divide by zero, on some processors only; the
        # first solution is good enough then. DE: Bei perfekter Passung kann die Verfeinerung
        # durch null teilen, je nach Prozessor; dann genügt die erste Lösung.
        finer = cv2.solvePnPRefineLM(model, seen, k, None, rvec.copy(), tvec.copy())
        if all(np.isfinite(part).all() for part in finer):
            rvec, tvec = finer
        shown = cv2.projectPoints(model, rvec, tvec, k, None)[0].reshape(-1, 2)
        error = float(np.sqrt(((shown - seen) ** 2).sum(axis=1).mean()))
        # The first solution can be NaN too (DE: auch die erste Lösung kann NaN sein).
        error = error if np.isfinite(error) else np.inf
        return error, k, np.column_stack([cv2.Rodrigues(rvec)[0], tvec])

    focals = np.geomspace(0.3 * width, 5.0 * width, 40)
    errors = [pose(f)[0] for f in focals]
    best = int(np.argmin(errors))
    lo, hi = focals[max(0, best - 1)], focals[min(len(focals) - 1, best + 1)]
    fine = np.geomspace(lo, hi, 25)
    focal = fine[int(np.argmin([pose(f)[0] for f in fine]))]
    error, k, view = pose(focal)
    if not np.isfinite(error) or error > MAX_CAMERA_ERROR_SHARE * width:
        return None
    centre = -view[:, :3].T @ view[:, 3]
    if centre[2] < 0:
        # Clicked corners can run the other way round, then z points into the floor.
        # DE: Bei anderer Umlaufrichtung der Ecken zeigt z in den Boden.
        view = view * [1, 1, -1, 1]
        centre = centre * [1, 1, -1]
    if not CAMERA_HEIGHT_RANGE_M[0] <= centre[2] <= CAMERA_HEIGHT_RANGE_M[1]:
        return None
    return Camera(k @ view, centre, error)


@dataclass(frozen=True)
class FlightParams:
    noise_px: float = 4.0  # at 1920 px width; how far a sighting lies from the flight
    break_cost: float = 22.0
    max_flight_s: float = 3.5
    max_gap_s: float = 1.2  # a flight is not followed over a longer stretch without the ball
    min_depth_m: float = 2.0  # the ball does not come closer to the camera
    impossible_cost: float = 60.0  # per metre too close to the camera or below the floor
    # What a flight may look like before the sightings speak: anywhere around the court.
    # DE: Was ein Flug vor den Sichtungen sein darf: überall rund ums Feld.
    place_sigma_m: tuple[float, float, float] = (6.0, 10.0, 3.0)
    speed_sigma_mps: tuple[float, float, float] = (6.0, 10.0, 6.0)


@dataclass(frozen=True)
class Flight:
    """One stretch without a touch: ``place + speed·t − g·t²/2``, t from ``t0`` on.

    DE: Ein Stück ohne Berührung, t ab ``t0``.
    """

    first: int  # index of the first and last sighting that belong to it
    last: int
    t0: float
    place: np.ndarray
    speed: np.ndarray

    def at(self, t_s) -> np.ndarray:
        dt = np.atleast_1d(np.asarray(t_s, dtype=np.float64)) - self.t0
        out = self.place + dt[:, None] * self.speed
        out[:, 2] -= 0.5 * GRAVITY_MPS2 * dt**2
        return out

    def speed_at(self, t_s: float) -> np.ndarray:
        return self.speed - [0, 0, GRAVITY_MPS2 * (t_s - self.t0)]


def sighting_rows(camera: Camera, pixels: np.ndarray, noise_px: float, depth: np.ndarray):
    """Two linear equations ``a·X = b`` per sighting, in units of the noise.

    DE: Zwei lineare Gleichungen ``a·X = b`` je Sichtung, in Einheiten des Rauschens.
    """
    p = camera.matrix
    a = np.stack([p[0, :3] - pixels[:, :1] * p[2, :3], p[1, :3] - pixels[:, 1:] * p[2, :3]], axis=1)
    b = np.column_stack([pixels[:, 0] * p[2, 3] - p[0, 3], pixels[:, 1] * p[2, 3] - p[1, 3]])
    scale = 1.0 / (noise_px * np.maximum(depth, 1.0))
    return a * scale[:, None, None], b * scale[:, None]


MID_COURT = np.array([COURT_WIDTH_M / 2, COURT_LENGTH_M / 2, 2.5])


def find_flights(
    times_s: np.ndarray,
    pixels: np.ndarray,
    camera: Camera,
    *,
    width_px: float,
    params: FlightParams | None = None,
) -> list[Flight]:
    """Cut the sightings into flights: the cheapest way to explain all of them.

    Every new flight costs ``break_cost``, every sighting its squared distance from the
    flight. Dynamic programming finds the best cut; the fits of all flights that end at a
    sighting are solved together.
    DE: Sichtungen in Flüge schneiden: die billigste Erklärung. Jeder neue Flug kostet
    ``break_cost``, jede Sichtung ihren quadrierten Abstand. Dynamische Programmierung findet
    den besten Schnitt.
    """
    params = params or FlightParams()
    n = len(times_s)
    if n < 3:
        return []
    noise = params.noise_px * width_px / 1920.0
    depth = np.full(n, float(camera.depth(MID_COURT)[0]))
    a, b = sighting_rows(camera, pixels, noise, depth)

    prior = np.diag(1.0 / np.square([*params.place_sigma_m, *params.speed_sigma_mps]))
    prior_mean = np.concatenate([MID_COURT, np.zeros(3)])

    best = np.full(n + 1, np.inf)
    best[0] = 0.0
    before = np.zeros(n + 1, dtype=int)
    # Normal equations of the flights that began at each open start (time from the start).
    # DE: Normalgleichungen der Flüge ab jedem offenen Beginn (Zeit ab dem Beginn).
    starts: np.ndarray = np.empty(0, dtype=int)
    normal = np.empty((0, 6, 6))
    right = np.empty((0, 6))
    square = np.empty(0)
    for k in range(n):
        if k and times_s[k] - times_s[k - 1] > params.max_gap_s:
            starts, normal, right, square = starts[:0], normal[:0], right[:0], square[:0]
        starts = np.append(starts, k)
        normal = np.concatenate([normal, prior[None]])
        right = np.concatenate([right, (prior @ prior_mean)[None]])
        square = np.append(square, prior_mean @ prior @ prior_mean)
        keep = times_s[k] - times_s[starts] <= params.max_flight_s
        starts, normal, right, square = starts[keep], normal[keep], right[keep], square[keep]

        dt = times_s[k] - times_s[starts]
        rows = np.concatenate(
            [np.broadcast_to(a[k], (len(dt), 2, 3)), dt[:, None, None] * a[k]], axis=2
        )
        drop = a[k][:, 2][None] * (0.5 * GRAVITY_MPS2 * dt**2)[:, None]
        target = b[k][None] + drop
        normal = normal + np.einsum("nij,nik->njk", rows, rows)
        right = right + np.einsum("nij,ni->nj", rows, target)
        square = square + (target**2).sum(axis=1)
        solved = np.linalg.solve(normal, right[:, :, None])[:, :, 0]
        cost = np.maximum(square - (right * solved).sum(axis=1), 0.0)
        # The equations also hold for a "ball" inside the lens, and count too little for a
        # near one. DE: Die Gleichungen gelten auch für einen „Ball“ in der Linse und zählen
        # bei einem nahen zu wenig.
        first_m = solved[:, :3]
        last_m = first_m + dt[:, None] * solved[:, 3:]
        last_m[:, 2] -= 0.5 * GRAVITY_MPS2 * dt**2
        away = np.minimum(camera.depth(first_m), camera.depth(last_m))
        lowest = np.minimum(first_m[:, 2], last_m[:, 2])
        cost = cost * np.square(depth[k] / np.clip(away, params.min_depth_m, None))
        cost += params.impossible_cost * (
            np.clip(params.min_depth_m - away, 0, None) + np.clip(-0.3 - lowest, 0, None)
        )
        total = best[starts] + cost + params.break_cost
        choice = int(np.argmin(total))
        best[k + 1], before[k + 1] = total[choice], starts[choice]

    cuts = []
    end = n
    while end > 0:
        cuts.append((before[end], end - 1))
        end = before[end]
    return [
        _fit(times_s, pixels, camera, noise, first, last, prior, prior_mean)
        for first, last in reversed(cuts)
    ]


def _fit(times_s, pixels, camera, noise, first, last, prior, prior_mean) -> Flight:
    """Final fit of one flight, with the real distance of every sighting.

    DE: Endgültige Anpassung eines Flugs mit dem echten Abstand jeder Sichtung.
    """
    span = slice(first, last + 1)
    dt = times_s[span] - times_s[first]
    fall = 0.5 * GRAVITY_MPS2 * dt**2
    depth = np.full(len(dt), float(camera.depth(MID_COURT)[0]))
    solved = prior_mean
    for _ in range(3):
        a, b = sighting_rows(camera, pixels[span], noise, depth)
        rows = np.concatenate([a, dt[:, None, None] * a], axis=2).reshape(-1, 6)
        target = (b + a[:, :, 2] * fall[:, None]).ravel()
        solved = np.linalg.solve(rows.T @ rows + prior, rows.T @ target + prior @ prior_mean)
        places = solved[:3] + dt[:, None] * solved[3:]
        places[:, 2] -= fall
        depth = camera.depth(places)
    return Flight(first, last, float(times_s[first]), solved[:3], solved[3:])
