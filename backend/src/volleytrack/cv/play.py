"""Where is the game on? A quick look for the ball in the air (D41).

People do not tell play from a break: on the owner's match clip they move just as much
between rallies as during them. The ball does: in play it is above the players' heads
every few seconds, in a break it is held or rolls on the floor. So a small model looks at
about five frames per second and keeps ball candidates above the floor's horizon line.
Everything seen above that line is higher than the camera, however far away it is, so no
distance to the ball is needed.
DE: Wo wird gespielt? Personen bewegen sich in Pausen genauso viel wie im Ballwechsel. Der
Ball verrät es: im Spiel ist er alle paar Sekunden über den Köpfen, sonst in der Hand oder
am Boden. Ein kleines Modell sieht etwa fünf Frames pro Sekunde an und behält Kandidaten
über der Horizontlinie des Bodens: alles darüber ist höher als die Kamera.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from volleytrack.cv.ball import BallTrackParams, candidate_points
from volleytrack.cv.geometry import (
    COURT_WIDTH_M,
    NET_Y_M,
    Court,
    CourtMap,
    court_volume_polygon,
    project_points,
)
from volleytrack.cv.rows import Rows

PLAY_MODEL = "yolo11n.pt"
PLAY_IMGSZ = 1280
PLAY_SAMPLES_PER_S = 5.0
# Raise when the search changes, so stored results are computed again.
# DE: Erhöhen, wenn sich die Suche ändert, damit gespeicherte Ergebnisse neu entstehen.
PLAY_VERSION = 1


@dataclass(frozen=True)
class PlayParams:
    # From a higher camera (stand, gallery) a ball in play may stay below the horizon.
    # DE: Bei höherer Kamera (Tribüne) kann der Spielball unter dem Horizont bleiben.
    max_camera_height_m: float = 4.5
    min_share_above: float = 0.1  # of the picture height above the horizon
    merge_s: float = 8.0  # the small model misses a flying ball for a few seconds
    lead_s: float = 4.0  # serve position and toss before the ball is first seen up
    tail_s: float = 3.0  # landing
    min_play_share: float = 0.1  # less than this is a failed search, not a quiet match


def _height_sign(homography: np.ndarray) -> float:
    centre = project_points(np.linalg.inv(homography), [[COURT_WIDTH_M / 2, NET_Y_M]])[0]
    return 1.0 if homography[2] @ np.array([centre[0], centre[1], 1.0]) >= 0 else -1.0


def above_horizon(homography: Court, points_px: np.ndarray) -> np.ndarray:
    """Mask of image points above the floor's horizon, i.e. higher than the camera.

    DE: Maske der Bildpunkte über dem Horizont des Bodens, also höher als die Kamera.
    """
    court = CourtMap.of(homography)
    points = court.straighten(points_px)
    w = np.column_stack([points, np.ones(len(points))]) @ court.homography[2]
    return w * _height_sign(court.homography) < 0


def camera_height_m(homography: Court) -> float | None:
    """Height of the camera above the floor; None when it looks (almost) straight down.

    The horizon crosses everything at camera height, so it is the distance between the court
    centre and the horizon above it, in pixels per metre at the court centre.
    DE: Kamerahöhe über dem Boden; None beim Blick (fast) senkrecht nach unten. Der Horizont
    liegt überall auf Kamerahöhe.
    """
    # Without the lens: only distances near the court centre are compared.
    # DE: Ohne Linse: verglichen werden nur Abstände nahe der Feldmitte.
    homography = CourtMap.of(homography).homography
    inverse = np.linalg.inv(homography)
    middle = (COURT_WIDTH_M / 2, NET_Y_M)
    centre, right, back = project_points(
        inverse, [middle, (middle[0] + 0.5, middle[1]), (middle[0], middle[1] + 0.5)]
    )
    a, b, c = homography[2]
    if abs(b) < 1e-12:
        return None
    horizon_y = -(a * centre[0] + c) / b
    px_per_m = np.linalg.svd(np.array([right - centre, back - centre]) / 0.5, compute_uv=False)[0]
    height = (centre[1] - horizon_y) / px_per_m
    return float(height) if height > 0 else None


def can_search_play(
    homography: Court, width_px: int, height_px: int, params: PlayParams | None = None
) -> bool:
    """Whether a ball in play shows above the horizon from this camera.

    DE: Ob ein Spielball aus dieser Kamera über dem Horizont erscheint.
    """
    params = params or PlayParams()
    height_m = camera_height_m(homography)
    if height_m is None or height_m > params.max_camera_height_m:
        return False
    line = np.column_stack(
        [np.full(3, width_px / 2), np.array([0.0, params.min_share_above, 1.0]) * height_px]
    )
    top, upper, bottom = above_horizon(homography, line)
    return bool(top and upper and not bottom)


def find_play(
    candidates: Rows,
    *,
    homography: Court,
    width_px: int,
    height_px: int,
    fps: float,
    sample_stride: int,
    total_frames: int,
    params: PlayParams | None = None,
) -> tuple[tuple[int, int], ...] | None:
    """Frame ranges with play from sparse ball candidates; None if the search failed.

    Meant to be generous: a range too many costs time, a missing one costs a rally its ball.
    DE: Frame-Bereiche mit Spiel aus spärlichen Ballkandidaten; None, wenn die Suche
    scheiterte. Absichtlich großzügig: ein Bereich zu viel kostet Zeit, ein fehlender den Ball.
    """
    params = params or PlayParams()
    points = candidate_points(
        candidates,
        fps=fps / sample_stride,
        width_px=float(width_px),
        frame_step=sample_stride,
        roi=court_volume_polygon(homography, width_px, height_px),
        params=BallTrackParams(),
    )
    frames = [
        frame for frame in sorted(points) if above_horizon(homography, points[frame][:, :2]).any()
    ]
    lead, tail = round(params.lead_s * fps), round(params.tail_s * fps)
    spans = merge_spans(
        [(frame - lead, frame + tail) for frame in frames],
        total_frames=total_frames,
        gap=round(params.merge_s * fps) - lead - tail,
    )
    covered = sum(last - first + 1 for first, last in spans)
    if covered < params.min_play_share * total_frames:
        return None
    return spans


def merge_spans(
    spans: list[tuple[int, int]], *, total_frames: int, gap: int = 0
) -> tuple[tuple[int, int], ...]:
    """Sort, cut to the video and join ranges with at most ``gap`` frames between them.

    DE: Sortieren, auf das Video begrenzen und Bereiche mit höchstens ``gap`` Frames
    Abstand verbinden.
    """
    out: list[tuple[int, int]] = []
    for first, last in sorted(spans):
        first, last = max(0, first), min(total_frames - 1, last)
        if last < first:
            continue
        if out and first - out[-1][1] - 1 <= max(0, gap):
            out[-1] = (out[-1][0], max(out[-1][1], last))
        else:
            out.append((first, last))
    return tuple(out)
