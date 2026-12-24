"""How fast a serve left the hand (SPEC §5.8c). Always an estimate.

``flight.py`` finds flights without air drag, good enough to tell touches apart. For a speed
that is not enough: a volleyball is light and loses about a quarter of its speed on the way
to the receiver. Here one serve is fitted again with drag, held at both ends by where the
server and the receiver stood, because one camera alone sees depth badly. The spread of the
fit is the error shown, and a serve that stays too uncertain gets no speed at all.
DE: Wie schnell ein Aufschlag die Hand verließ, immer eine Schätzung. ``flight.py`` rechnet
ohne Luftwiderstand; ein Volleyball verliert aber etwa ein Viertel seines Tempos. Der Flug wird
daher mit Luftwiderstand neu angepasst, an beiden Enden gehalten durch die Standorte von
Aufschläger und Annahmespieler, da eine Kamera allein die Tiefe schlecht sieht. Die Streuung
ist der gezeigte Fehler; ein zu unsicherer Aufschlag bekommt kein Tempo.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace

import numpy as np
from scipy.optimize import least_squares

from volleytrack.cv.flight import GRAVITY_MPS2, Camera
from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, NET_Y_M, CourtMap
from volleytrack.cv.reuse import Kept, key_of
from volleytrack.cv.touches import BALL_RADIUS_M, SERVE

# Deceleration by drag = DRAG · speed²: air density · drag coefficient · area / (2 · mass),
# with 1.2 kg/m³, 0.035 m², 0.27 kg and a coefficient around 0.25 at the speed of serves.
# DE: Verzögerung durch Luft = DRAG · Tempo²; Beiwert um 0,25 bei Aufschlagtempo.
DRAG_PER_M = 0.019
DRAG_SPREAD = 0.35  # log scale: float and spin serves differ (DE: Flatter- und Spin-Aufschlag)
STEP_S = 0.01


@dataclass(frozen=True)
class ServeParams:
    noise_px: float = 4.0  # at 1920 px width
    # Errors of the ball finder last a few frames, so neighbours say little new.
    # DE: Fehler der Ballsuche dauern einige Frames; Nachbarn sagen wenig Neues.
    error_lasts_s: float = 0.1
    server_sigma_m: float = 0.6
    # Server not seen: somewhere behind the end line, more likely in the middle.
    # DE: Aufschläger nicht gesehen: irgendwo hinter der Grundlinie.
    unseen_sigma_m: tuple[float, float] = (2.5, 1.0)
    unseen_behind_m: float = 0.3
    contact_z_m: tuple[float, float] = (2.6, 0.4)
    receiver_sigma_m: float = 0.9
    receive_z_m: tuple[float, float] = (0.8, 0.5)
    contact_sigma_s: float = 0.03
    min_sightings: int = 6
    min_flight_s: float = 0.35
    # A ball hit from below the hips is a dig, whatever it is called; and a receiver who is
    # only a guess must not hold the flight.
    # DE: Ein unterhalb der Hüfte gespielter Ball ist eine Abwehr, egal wie er heißt; ein nur
    # geratener Annahmespieler darf den Flug nicht festhalten.
    lowest_contact_m: float = 1.0
    min_receiver_confidence: float = 0.6
    speed_range_mps: tuple[float, float] = (7.0, 38.0)
    max_error_share: float = 0.15
    max_misfit: float = 2.5  # typical distance from the sightings, in units of the noise


@dataclass(frozen=True)
class ServeSpeed:
    speed_mps: float  # when the ball left the hand (DE: beim Verlassen der Hand)
    error_mps: float  # one standard deviation
    sightings: int


def fly(place: np.ndarray, speed: np.ndarray, drag: float, times_s: np.ndarray) -> np.ndarray:
    """Places (n, 3) at ``times_s`` after the hit, with gravity and air drag.

    DE: Orte (n, 3) zu ``times_s`` nach dem Schlag, mit Schwerkraft und Luftwiderstand.
    """
    steps = max(1, int(np.ceil(max(float(np.max(times_s)), STEP_S) / STEP_S)))
    grid = np.arange(steps + 1) * STEP_S
    out = np.empty((steps + 1, 3))
    x, v = np.array(place, dtype=np.float64), np.array(speed, dtype=np.float64)
    out[0] = x
    for k in range(steps):
        # Midpoint rule (DE: Mittelpunktregel).
        middle = v + 0.5 * STEP_S * _pull(v, drag)
        x = x + STEP_S * middle
        v = v + STEP_S * _pull(middle, drag)
        out[k + 1] = x
    return np.column_stack([np.interp(times_s, grid, out[:, axis]) for axis in range(3)])


def _pull(speed: np.ndarray, drag: float) -> np.ndarray:
    return -drag * np.sqrt(speed @ speed) * speed - np.array([0.0, 0.0, GRAVITY_MPS2])


def serve_speed(
    times_s: np.ndarray,
    pixels: np.ndarray,
    camera: Camera,
    *,
    width_px: float,
    contact_s: float,
    arrival_s: float,
    side: int,
    server_m: tuple[float, float] | None = None,
    receiver_m: tuple[float, float] | None = None,
    params: ServeParams | None = None,
) -> ServeSpeed | None:
    """Speed of one serve, or None when it cannot be told well enough.

    ``pixels`` are straightened (``CourtMap.straighten``). ``side`` is the half the serve
    comes from: 0 = y below the net, 1 = above. ``server_m`` and ``receiver_m`` are where the
    two stood, None if not seen.
    DE: Tempo eines Aufschlags oder None, wenn es nicht genau genug bestimmbar ist. ``side``:
    Hälfte, aus der er kommt. ``server_m``/``receiver_m``: Standorte, None wenn nicht gesehen.
    """
    params = params or ServeParams()
    flying = (times_s >= contact_s) & (times_s <= arrival_s)
    t, seen = times_s[flying] - contact_s, np.asarray(pixels, dtype=np.float64)[flying]
    flight_s = arrival_s - contact_s
    if len(t) < params.min_sightings or t[-1] - t[0] < params.min_flight_s:
        return None

    away = 1.0 if side == 0 else -1.0
    if server_m is not None:
        start_m, start_sigma = np.array(server_m), np.full(2, params.server_sigma_m)
    else:
        end_line = 0.0 if side == 0 else COURT_LENGTH_M
        start_m = np.array([COURT_WIDTH_M / 2, end_line - away * params.unseen_behind_m])
        start_sigma = np.array(params.unseen_sigma_m)
    end_m = np.array(receiver_m) if receiver_m is not None else None

    frame_s = float(np.median(np.diff(t)))
    noise = params.noise_px * width_px / 1920.0
    noise *= np.sqrt(max(1.0, params.error_lasts_s / max(frame_s, 1e-3)))

    def misfits(q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Distance from the sightings (n, 2) and from what is known, in standard deviations."""
        late_s, drag = q[6] * params.contact_sigma_s, DRAG_PER_M * np.exp(q[7] * DRAG_SPREAD)
        path = fly(q[:3], q[3:6], drag, np.maximum(np.append(t, flight_s) - late_s, 0.0))
        known = [
            *((q[:2] - start_m) / start_sigma),
            (q[2] - params.contact_z_m[0]) / params.contact_z_m[1],
            q[6],
            q[7],
        ]
        if end_m is not None:
            known += [
                *((path[-1, :2] - end_m) / params.receiver_sigma_m),
                (path[-1, 2] - params.receive_z_m[0]) / params.receive_z_m[1],
            ]
        return (camera.project(path[:-1]) - seen) / noise, np.array(known)

    def cost(q: np.ndarray) -> np.ndarray:
        off, known = misfits(q)
        # A wrong sighting must not bend the flight. DE: Fehlsichtungen verbiegen nichts.
        size = np.maximum(np.linalg.norm(off, axis=1), 1e-9)
        soft = np.where(size > 1.5, np.sqrt(np.maximum(3.0 * size - 2.25, 0.0)) / size, 1.0)
        return np.append((off * soft[:, None]).ravel(), known)

    goal = end_m if end_m is not None else np.array([start_m[0], NET_Y_M + away * 6.0])
    guess = np.zeros(8)
    guess[:3] = [*start_m, params.contact_z_m[0]]
    guess[3:5] = 1.2 * (goal - start_m) / flight_s
    guess[5] = (params.receive_z_m[0] - guess[2]) / flight_s + 0.5 * GRAVITY_MPS2 * flight_s
    try:
        fit = least_squares(cost, guess, x_scale=[1, 1, 1, 5, 5, 5, 1, 1], max_nfev=60)
        covariance = np.linalg.inv(fit.jac.T @ fit.jac)
    except (ValueError, np.linalg.LinAlgError):
        return None

    off, _ = misfits(fit.x)
    # Back to the scatter of single sightings (DE: zurück zur Streuung einzelner Sichtungen).
    typical = float(np.median(np.linalg.norm(off, axis=1))) * noise * 1920.0 / width_px
    v = fit.x[3:6]
    speed = float(np.linalg.norm(v))
    if speed <= 0 or v[1] * away <= 0 or typical > params.max_misfit * params.noise_px:
        return None
    along = v / speed
    error = float(np.sqrt(along @ covariance[3:6, 3:6] @ along))
    low, high = params.speed_range_mps
    if not low <= speed <= high or error > params.max_error_share * speed:
        return None
    return ServeSpeed(speed, error, len(t))


def measure_serve(
    play: dict,
    times_s: np.ndarray,
    pixels: np.ndarray,
    court: CourtMap,
    camera: Camera,
    *,
    fps: float,
    width_px: float,
    kept: Kept | None = None,
) -> tuple[dict, ServeSpeed] | None:
    """The serve of one rally with its speed, from the actions found in it (SPEC §5.8b).

    ``play`` holds ``touches`` and ``ending`` as kept in ``touches.json``. None without a
    serve, without anything that says where it came down, or when the speed stays too
    uncertain. ``pixels`` are as seen, not straightened. ``kept``: a serve with the same input
    as in an earlier run is not fitted again.
    DE: Der Aufschlag eines Ballwechsels mit Tempo, aus den Aktionen in ``touches.json``. None
    ohne Aufschlag, ohne bekanntes Ziel oder bei zu unsicherem Tempo. ``kept``: ein Aufschlag
    mit gleicher Eingabe wie in einem früheren Lauf wird nicht erneut angepasst.
    """
    touches, ending = play["touches"], play["ending"]
    at = next((k for k, touch in enumerate(touches) if touch["kind"] == SERVE), None)
    if at is None:
        return None
    serve, params = touches[at], ServeParams()
    # The moment of a serve is only sure next to a person who hit it.
    # DE: Der Moment des Aufschlags ist nur neben einer Person sicher, die ihn schlug.
    if serve["stand_m"] is None or serve["z_m"] < params.lowest_contact_m:
        return None
    if not serve.get("time_sure", True):
        return None
    target = touches[at + 1] if at + 1 < len(touches) else ending
    if target is None:
        return None
    if target is ending:
        params = replace(params, receive_z_m=(BALL_RADIUS_M, 0.1))
        end_m = (target["x_m"], target["y_m"])
    else:
        end_m = (
            target["stand_m"] if target["confidence"] >= params.min_receiver_confidence else None
        )
    contact_s, arrival_s = serve["frame"] / fps, target["frame"] / fps
    times_s = np.asarray(times_s, dtype=np.float64)
    flying = (times_s >= contact_s) & (times_s <= arrival_s)
    times_s, points = times_s[flying], court.straighten(pixels[flying])
    server_m = serve["stand_m"]
    key = ""
    if kept is not None:
        matrix = camera.matrix
        known = (width_px, contact_s, arrival_s, tuple(server_m), end_m and tuple(end_m), params)
        key = key_of("serve", times_s, points, matrix, *known)
        if key in kept:
            return (serve, ServeSpeed(**kept[key])) if kept[key] else None
    found = serve_speed(
        times_s,
        points,
        camera,
        width_px=width_px,
        contact_s=contact_s,
        arrival_s=arrival_s,
        side=int(server_m[1] >= NET_Y_M),
        server_m=server_m,
        receiver_m=end_m,
        params=params,
    )
    if kept is not None:
        kept[key] = asdict(found) if found is not None else None
    return (serve, found) if found is not None else None
