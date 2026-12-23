"""Smooth player paths on the floor (SPEC §5.7).

One pixel at the feet is a centimetre near the camera and ten or more on the far side, mostly
along the view. So every sample carries its own uncertainty on the floor, and the path is the
one that fits the samples as well as they deserve while accelerating like a person. Samples
far off the path (feet hidden, box cut by the net) lose their weight.
DE: Laufwege am Boden glätten. Ein Pixel an den Füßen ist nahe der Kamera ein Zentimeter, auf
der hinteren Seite zehn und mehr, vor allem längs der Blickrichtung. Jedes Sample hat daher
eine eigene Unsicherheit am Boden; gesucht ist der Weg, der dazu passt und wie ein Mensch
beschleunigt. Ausreißer (Füße verdeckt, Box vom Netz abgeschnitten) verlieren ihr Gewicht.
"""

from __future__ import annotations

import numpy as np
from scipy.linalg import solveh_banded
from scipy.ndimage import maximum_filter1d, minimum_filter1d

from volleytrack.cv.geometry import Court, CourtMap

# Uncertainty of the foot point as a share of the box height (a person is about 1.8 m).
# DE: Unsicherheit des Fußpunkts als Anteil der Boxhöhe.
ANKLE_SIGMA = 0.02
BOX_SIGMA = 0.04
MIN_SIGMA_PX = 1.0
# Detector errors last a few frames, so 60 fps do not say twice as much as 30.
# DE: Fehler des Detektors dauern einige Frames; 60 fps sagen nicht doppelt so viel wie 30.
ERROR_LASTS_S = 0.1
# How much a player's velocity changes: variance per second, in (m/s)²/s.
# DE: Wie stark sich die Geschwindigkeit eines Spielers ändert: Varianz pro Sekunde.
AGILITY = 12.0
OUTLIER_SIGMAS = 2.5
ITERATIONS = 6

# The track went over to another person: the place before and after differs by more than
# anyone can run.
# DE: Der Track sprang auf eine andere Person: der Ort davor und danach liegt weiter
# auseinander, als jemand laufen kann.
JUMP_WINDOW_S = 0.3
JUMP_M = 3.5

STILL_WINDOW_S = 1.0
STILL_EXTENT_M = 0.15
STILL_MAX_EXTENT_M = 0.4


def floor_information(
    court: Court, xy_m: np.ndarray, height_px: np.ndarray, from_ankles: np.ndarray, *, fps: float
) -> np.ndarray:
    """Inverse covariance (n, 2, 2) of floor positions, from the picture scale there.

    DE: Inverse Kovarianz (n, 2, 2) der Bodenpositionen aus dem Bildmaßstab an der Stelle.
    """
    court = CourtMap.of(court)
    step_m = 0.05
    slopes = np.stack(
        [
            (court.to_image(xy_m + axis) - court.to_image(xy_m - axis)) / (2 * step_m)
            for axis in (np.array([step_m, 0.0]), np.array([0.0, step_m]))
        ],
        axis=2,
    )
    sigma_px = np.maximum(np.where(from_ankles, ANKLE_SIGMA, BOX_SIGMA) * height_px, MIN_SIGMA_PX)
    share = min(1.0, 1.0 / (ERROR_LASTS_S * fps))
    return np.einsum("nki,nkj->nij", slopes, slopes) * (share / sigma_px**2)[:, None, None]


def jumps(xy_m: np.ndarray, *, fps: float) -> np.ndarray:
    """Sample numbers where a new person starts (DE: Samples, an denen eine neue Person beginnt)."""
    window = max(2, round(JUMP_WINDOW_S * fps))
    steps = np.hypot(*np.diff(xy_m, axis=0).T)
    out: list[int] = []
    for k in np.flatnonzero(steps > JUMP_M / 2) + 1:
        first = out[-1] if out else 0
        # Two windows on each side: feet hidden for a moment come back, a person does not.
        # DE: Zwei Fenster je Seite: kurz verdeckte Füße kommen zurück, eine Person nicht.
        sides = [
            [
                xy_m[max(first, k - 2 * window) : max(first, k - window)],
                xy_m[max(first, k - window) : k],
            ],
            [xy_m[k : k + window], xy_m[k + window : k + 2 * window]],
        ]
        before, after = (
            [np.median(part, axis=0) for part in side if len(part) >= 2] for side in sides
        )
        if not before or not after:
            continue
        if min(np.hypot(*(a - b)) for a in after for b in before) > JUMP_M:
            out.append(int(k))
    return np.array(out, dtype=np.int64)


def smooth_path(
    index: np.ndarray, xy_m: np.ndarray, information: np.ndarray, n: int, *, fps: float
):
    """Path (n, 2) through samples at positions ``index`` of n frames, one frame apart.

    Least squares: weighted misfit plus the change of velocity, solved as one banded system,
    so long tracks stay fast. Repeated with outliers weighted down. Frames without a sample
    follow from the frames around them.
    DE: Weg (n, 2) durch Samples: gewichtete Abweichung plus Geschwindigkeitsänderung als ein
    Bandsystem. Wiederholt mit abgewerteten Ausreißern. Frames ohne Sample ergeben sich.
    """
    if len(index) < 3 or n < 3:
        at = np.arange(n)
        return np.column_stack([np.interp(at, index, xy_m[:, k]) for k in range(2)])
    stiffness = fps**3 / AGILITY
    # The matrix of squared second differences, for x and y interleaved.
    # DE: Matrix der quadrierten zweiten Differenzen, x und y abwechselnd.
    second = np.zeros((3, n))
    second[0, :-2] += 1.0
    second[0, 1:-1] += 4.0
    second[0, 2:] += 1.0
    second[1, 1:-1] -= 2.0
    second[1, 2:] -= 2.0
    second[2, 2:] = 1.0
    fixed = np.zeros((5, 2 * n))
    fixed[4] = np.repeat(stiffness * second[0], 2)
    fixed[2] = np.repeat(stiffness * second[1], 2)
    fixed[0] = np.repeat(stiffness * second[2], 2)

    weight = np.ones(len(index))
    path = np.empty((n, 2))
    for _ in range(ITERATIONS):
        info = information * weight[:, None, None]
        system = fixed.copy()
        system[4, 2 * index] += info[:, 0, 0]
        system[4, 2 * index + 1] += info[:, 1, 1]
        system[3, 2 * index + 1] += info[:, 0, 1]
        right = np.zeros(2 * n)
        right[2 * index] = info[:, 0, 0] * xy_m[:, 0] + info[:, 0, 1] * xy_m[:, 1]
        right[2 * index + 1] = info[:, 0, 1] * xy_m[:, 0] + info[:, 1, 1] * xy_m[:, 1]
        path = solveh_banded(system, right, check_finite=False).reshape(n, 2)
        off = xy_m - path[index]
        share = min(1.0, 1.0 / (ERROR_LASTS_S * fps))
        sigmas2 = np.einsum("ni,nij,nj->n", off, information, off) / share
        weight = 1.0 / (1.0 + sigmas2 / OUTLIER_SIGMAS**2)
    return path


def path_sigma_m(information: np.ndarray, *, fps: float) -> np.ndarray:
    """Uncertainty of the smoothed path at samples, along its worst direction.

    Steady state of the smoother for constant noise. DE: Unsicherheit des geglätteten Weges
    in der schlechtesten Richtung (eingeschwungener Zustand bei konstantem Rauschen).
    """
    trace = information[:, 0, 0] + information[:, 1, 1]
    det = information[:, 0, 0] * information[:, 1, 1] - information[:, 0, 1] ** 2
    smallest = trace / 2 - np.sqrt(np.maximum(trace**2 / 4 - det, 0.0))
    density = 1.0 / (np.maximum(smallest, 1e-9) * fps)
    return np.sqrt(2**-1.5 * density**0.75 * AGILITY**0.25)


def standing(path: np.ndarray, sigma_m: np.ndarray, *, fps: float) -> np.ndarray:
    """Mask of frames in which the player stays on the spot.

    The path of the second around a frame fits into a small area. What is left of the jitter
    there would otherwise add up to metres per minute.
    DE: Maske der Frames, in denen der Spieler auf der Stelle steht: der Weg der Sekunde
    ringsum passt in eine kleine Fläche. Restliches Zittern ergäbe sonst Meter pro Minute.
    """
    size = min(len(path), 2 * round(STILL_WINDOW_S * fps / 2) + 1)
    extent = np.hypot(
        *(
            maximum_filter1d(path[:, k], size, mode="nearest")
            - minimum_filter1d(path[:, k], size, mode="nearest")
            for k in range(2)
        )
    )
    small = extent < np.minimum(STILL_EXTENT_M + 2 * sigma_m, STILL_MAX_EXTENT_M)
    # Every frame of a small stretch stands, not only its middle.
    # DE: Jeder Frame eines kleinen Abschnitts steht, nicht nur seine Mitte.
    return maximum_filter1d(small.astype(np.uint8), size, mode="constant") > 0
