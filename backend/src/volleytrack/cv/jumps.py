"""How high players jump, from their skeletons (SPEC §5.7b). Always an estimate.

In the air only gravity moves the hips, so a jump is a stretch in which they follow a parabola
of known curvature. No walk, squat or detector jitter does that for a third of a second. The
height is how far the hips rose above where they are when the same person stands upright. Feet
would mislead: they are pulled up in the air.
DE: Wie hoch Spieler springen, aus den Skeletten; immer eine Schätzung. In der Luft bewegt nur
die Schwerkraft die Hüften, ein Sprung ist also ein Abschnitt, in dem sie einer Parabel mit
bekannter Krümmung folgen. Die Höhe ist, wie weit die Hüften über ihrer Höhe im aufrechten
Stand derselben Person lagen. Füße täuschen, denn sie werden in der Luft angezogen.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

from volleytrack.cv.flight import GRAVITY_MPS2, Camera
from volleytrack.cv.geometry import CourtMap
from volleytrack.cv.keypoints import (
    KP_MIN_CONF,
    L_ANKLE,
    L_HIP,
    NUM_KEYPOINTS,
    R_ANKLE,
    R_HIP,
)
from volleytrack.cv.rows import Rows

FEET_SEEN_S = 0.15
MAX_RAISED_S = 1.5


@dataclass(frozen=True)
class JumpParams:
    min_height_m: float = 0.28  # lower ones are hops, or jitter of the skeleton
    max_height_m: float = 1.15
    window_s: tuple[float, float] = (0.36, 0.95)  # length of the parabola looked for
    min_samples: int = 6
    max_gap_s: float = 0.22  # without a sample, inside the parabola
    max_misfit_m: float = 0.045
    # Curvature found without assuming gravity, as a share of it. Also catches a wrong place
    # on the floor, which makes the person too large or too small.
    # DE: Krümmung ohne Annahme der Schwerkraft, als deren Anteil. Fängt auch einen falschen
    # Ort am Boden ab, der die Person zu groß oder zu klein macht.
    gravity_share: tuple[float, float] = (0.65, 1.45)
    min_ankle_share: float = 0.35  # the feet leave the floor too, not only the hips
    stand_window_s: float = 6.0
    stand_percentile: float = 80.0
    min_stand_s: float = 1.0
    # Errors that no fit shows: how upright "standing" was, and the size of a metre there.
    # DE: Fehler, die keine Anpassung zeigt: wie aufrecht der Stand war, wie groß ein Meter.
    stand_error_m: float = 0.04
    scale_error: float = 0.045
    # Tracks often break in the crowd at the net. Without the feet at one end of the jump the
    # person is taken to come down where they left, give or take this much.
    # DE: Tracks reißen im Gedränge am Netz oft ab. Ohne die Füße an einem Ende gilt der Ort
    # des anderen, mit dieser Unsicherheit.
    unseen_ground_m: float = 0.6


@dataclass(frozen=True)
class Jump:
    track_id: str
    frame_idx: int  # highest point
    height_m: float
    error_m: float  # one standard deviation, roughly
    x_m: float
    y_m: float


def find_jumps(
    rows: Rows | list[dict],
    court: CourtMap,
    camera: Camera,
    *,
    fps: float,
    person_of: Mapping[str, str] | None = None,
    params: JumpParams | None = None,
) -> list[Jump]:
    """All jumps of all people, in order of time. ``rows`` carry ``track_id`` and ``kp``.

    ``person_of`` names the person behind a track, so that a jump may go on in the next track
    of the same player; a track it does not know stands for itself.
    DE: Alle Sprünge, zeitlich geordnet. ``person_of`` nennt die Person hinter einem Track,
    damit ein Sprung im nächsten Track desselben Spielers weitergehen kann.
    """
    rows = Rows.of(rows)
    if not len(rows) or "kp" not in rows:
        return []
    params = params or JumpParams()
    person_of = person_of or {}
    people: dict[str, list[Rows]] = {}
    for track_id, track in rows.groups("track_id").items():
        if track_id is not None:
            people.setdefault(person_of.get(track_id, track_id), []).append(track)
    out: list[Jump] = []
    for tracks in people.values():
        person = Rows.concat(tracks, ["frame_idx", "track_id", "kp"]).sorted_by("frame_idx")
        body = _Body.of(person, court)
        if body is not None:
            out += _jumps_of(body, camera, fps, params)
    return sorted(out, key=lambda jump: jump.frame_idx)


@dataclass(frozen=True)
class _Body:
    """Hips and ankles of one person where all four points are seen, in straightened pixels.

    DE: Hüften und Knöchel einer Person, wo alle vier Punkte sichtbar sind.
    """

    frames: np.ndarray
    tracks: np.ndarray  # track of every sample
    hips: np.ndarray
    ankles: np.ndarray
    floor: np.ndarray  # metres; only right while the feet are on the floor

    @classmethod
    def of(cls, person: Rows, court: CourtMap) -> _Body | None:
        points = person.column("kp").reshape(-1, NUM_KEYPOINTS, 3).astype(np.float64)
        needed = points[:, [L_HIP, R_HIP, L_ANKLE, R_ANKLE]]
        seen = (needed[:, :, 2] >= KP_MIN_CONF).all(axis=1)
        # Two tracks of one person may overlap for a moment: one sample per frame.
        # DE: Zwei Tracks einer Person können sich kurz überlappen: ein Wert je Frame.
        frames = person.column("frame_idx").astype(np.int64)
        seen[1:] &= ~((frames[1:] == frames[:-1]) & seen[:-1])
        if not seen.any():
            return None
        needed = needed[seen]
        hips = court.straighten(needed[:, :2, :2].mean(axis=1))
        feet_px = needed[:, 2:, :2].mean(axis=1)
        return cls(
            frames[seen],
            person.column("track_id")[seen],
            hips,
            court.straighten(feet_px),
            court.to_court(feet_px),
        )


def height_above(camera: Camera, floor_m: np.ndarray, pixels: np.ndarray) -> np.ndarray:
    """How high above the floor places (n, 2) the picture points (n, 2) are, in metres.

    DE: Wie hoch die Bildpunkte über den Bodenorten liegen, in Metern.
    """
    p = camera.matrix
    a = np.stack([p[0, :3] - pixels[:, :1] * p[2, :3], p[1, :3] - pixels[:, 1:] * p[2, :3]], axis=1)
    b = np.column_stack([pixels[:, 0] * p[2, 3] - p[0, 3], pixels[:, 1] * p[2, 3] - p[1, 3]])
    left = b - np.einsum("nij,nj->ni", a[:, :, :2], floor_m)
    return (a[:, :, 2] * left).sum(axis=1) / (a[:, :, 2] ** 2).sum(axis=1)


def _jumps_of(body: _Body, camera: Camera, fps: float, params: JumpParams) -> list[Jump]:
    t = body.frames / fps
    # Hips over the own feet: right while standing, and good enough to know where to look
    # when the feet are in the air and the place on the floor is too far away.
    # DE: Hüften über den eigenen Füßen: richtig im Stand und in der Luft gut genug für die
    # Suche, auch wenn der Bodenort dann zu weit weg liegt.
    upright = height_above(camera, body.floor, body.hips)
    out: list[Jump] = []
    busy_until = -np.inf
    for first, last in _raised(body, t, camera, upright, params):
        if t[last] <= busy_until:
            continue
        around = np.abs(t - (t[first] + t[last]) / 2) <= params.stand_window_s
        still = around & ((t < t[first] - 0.3) | (t > t[last] + 0.3))
        if still.sum() < params.min_stand_s * fps * _density(body.frames[around]):
            continue
        stand_m = float(np.percentile(upright[still], params.stand_percentile))
        jump = _measure(body, t, camera, first, last, stand_m, params)
        if jump is not None:
            out.append(jump)
            busy_until = jump.frame_idx / fps + 0.3
    return out


def _density(frames: np.ndarray) -> float:
    """Samples per frame: 1 when every frame was looked at (DE: Samples je Frame)."""
    return 1.0 / max(1.0, float(np.median(np.diff(frames)))) if len(frames) > 1 else 1.0


def _raised(
    body: _Body, t: np.ndarray, camera: Camera, upright: np.ndarray, params: JumpParams
) -> list[tuple[int, int]]:
    """Stretches (first, last sample) in which the hips are clearly above their usual height.

    The place on the floor is held over the stretch: that of the lowest feet in the picture
    around it, the only ones that can be on the floor.
    DE: Abschnitte, in denen die Hüften klar höher als üblich liegen. Der Bodenort ist dabei
    der der tiefsten Füße im Bild rundherum; nur sie können am Boden sein.
    """
    n = len(t)
    if n < params.min_samples:
        return []
    # Lowest feet within half a second to each side. DE: Tiefste Füße in ± einer halben Sekunde.
    place = np.empty((n, 2))
    lo = np.searchsorted(t, t - 0.5, "left")
    hi = np.searchsorted(t, t + 0.5, "right")
    down = body.ankles[:, 1]
    for k in range(n):
        place[k] = body.floor[lo[k] + int(np.argmax(down[lo[k] : hi[k]]))]
    held = height_above(camera, place, body.hips)
    usual = float(np.percentile(upright, 60))
    high = held > usual + 0.5 * params.min_height_m
    edges = np.flatnonzero(np.diff(np.concatenate([[False], high, [False]]).astype(int)))
    out = []
    for first, end in edges.reshape(-1, 2):
        # Longer than any jump: the size of the person is off (sitting on a stand, wrong place).
        # DE: Länger als jeder Sprung: Die Größe der Person stimmt nicht (Tribüne, falscher Ort).
        if 0.1 <= t[end - 1] - t[first] <= MAX_RAISED_S:
            out.append((int(first), int(end - 1)))
    return out


def _measure(
    body: _Body,
    t: np.ndarray,
    camera: Camera,
    first: int,
    last: int,
    stand_m: float,
    params: JumpParams,
) -> Jump | None:
    """The best parabola around a raised stretch, and the height of its top.

    DE: Die beste Parabel um einen erhöhten Abschnitt und die Höhe ihres Scheitels.
    """
    shortest, longest = params.window_s
    lo = int(np.searchsorted(t, t[first] - 0.4, "left"))
    hi = int(np.searchsorted(t, t[last] + 0.4, "right"))
    # The parabola has to cover the middle of the stretch (DE: die Mitte muss darin liegen).
    middle = (t[first] + t[last]) / 2
    best: tuple[float, Jump] | None = None
    for i in range(lo, hi):
        if t[i] > middle:
            break
        for j in range(i + params.min_samples - 1, hi):
            length = t[j] - t[i]
            if length < shortest or t[j] < middle:
                continue
            if length > longest:
                break
            if np.max(np.diff(t[i : j + 1])) > params.max_gap_s:
                break
            found = _parabola(body, t, camera, i, j, stand_m, params)
            # Prefer long stretches; the last few centimetres of misfit count less.
            # DE: Lange Abschnitte bevorzugen.
            if found is not None and (best is None or found[0] > best[0]):
                best = found
    return best[1] if best else None


def _parabola(
    body: _Body,
    t: np.ndarray,
    camera: Camera,
    i: int,
    j: int,
    stand_m: float,
    params: JumpParams,
) -> tuple[float, Jump] | None:
    span = slice(i, j + 1)
    dt = t[span] - t[i]
    centred = dt - dt.mean()
    spread = float(centred @ centred)
    # The part of a square that no straight line explains: gives the curvature found.
    # DE: Der Teil eines Quadrats, den keine Gerade erklärt: liefert die Krümmung.
    bend = centred**2 - np.mean(centred**2)
    bend -= centred * float(centred @ bend) / spread
    bend /= float(bend @ bend)
    low, high = params.gravity_share
    fall = 0.5 * GRAVITY_MPS2 * dt**2
    # The height needs the place on the floor, and the place needs the moments the feet left
    # and came back, which follow from the height: two rounds settle it.
    # DE: Die Höhe braucht den Bodenort, der Ort die Momente von Absprung und Landung, und
    # die folgen aus der Höhe: zwei Durchgänge genügen.
    off_s, on_s = t[i], t[j]
    for _ in range(3):
        off, on = _ground(body, t, off_s, -1), _ground(body, t, on_s, 1)
        if off is None and on is None:
            return None
        guessed = off is None or on is None
        off, on = (on if off is None else off), (off if on is None else on)
        share = np.clip((t[span] - off_s) / (on_s - off_s), 0.0, 1.0)
        floor = off + share[:, None] * (on - off)
        hips = height_above(camera, floor, body.hips[span])
        curvature = -2 * float(bend @ hips) / GRAVITY_MPS2
        # Far from gravity already: no better place on the floor will mend that.
        # DE: Weit weg von der Schwerkraft: das behebt auch ein besserer Bodenort nicht.
        if not 0.6 * low <= curvature <= 1.6 * high:
            return None
        # Without gravity the way of the hips is a straight line (DE: ohne g eine Gerade).
        line = hips + fall
        up_mps = float(centred @ line) / spread
        start_m = float(line.mean()) - up_mps * float(dt.mean())
        top_s = up_mps / GRAVITY_MPS2
        height_m = float(start_m + up_mps**2 / (2 * GRAVITY_MPS2) - stand_m)
        if not 0.1 <= height_m <= 2 * params.max_height_m or not 0.0 < top_s < dt[-1]:
            return None
        half_s = np.sqrt(2 * height_m / GRAVITY_MPS2)
        off_s, on_s = t[i] + top_s - half_s, t[i] + top_s + half_s
    misfit = float(np.sqrt(np.mean((start_m + up_mps * dt - line) ** 2)))
    if misfit > params.max_misfit_m or not 0.12 <= top_s <= dt[-1] - 0.12:
        return None
    if not params.min_height_m <= height_m <= params.max_height_m:
        return None
    # In the air longer than the height allows: not a jump of this person.
    # DE: Länger in der Luft, als die Höhe erlaubt: kein Sprung dieser Person.
    if dt[-1] > 2 * half_s + 0.2:
        return None
    if not low <= curvature <= high:
        return None
    ankles = height_above(camera, floor, body.ankles[span])
    middle = np.abs(dt - top_s) <= 0.1
    if not middle.any() or np.median(ankles[middle]) < params.min_ankle_share * height_m:
        return None

    top = int(np.argmin(np.abs(dt - top_s)))
    unseen_m = 0.0
    if guessed:
        # Half way through the jump half of the unseen way has been made.
        # DE: In der Mitte des Sprungs ist die Hälfte des ungesehenen Weges zurückgelegt.
        away = floor[top] - camera.centre[:2]
        moved = floor[top] + away / np.linalg.norm(away) * params.unseen_ground_m / 2
        higher = height_above(camera, moved[None], body.hips[span][top : top + 1])[0]
        unseen_m = float(abs(higher - hips[top]))
    error = np.sqrt(
        params.stand_error_m**2
        + (params.scale_error * (stand_m + height_m)) ** 2
        + (2 * misfit) ** 2 / len(dt)
        + unseen_m**2
    )
    jump = Jump(
        track_id=str(body.tracks[i + top]),
        frame_idx=int(body.frames[i + top]),
        height_m=height_m,
        error_m=float(error),
        x_m=float(floor[top, 0]),
        y_m=float(floor[top, 1]),
    )
    return float(dt[-1] - 4 * misfit), jump


def _ground(body: _Body, t: np.ndarray, at_s: float, side: int) -> np.ndarray | None:
    """Floor place of the feet just before (after) ``at_s``, when they were still (again) down.

    The lowest feet in the picture are the ones on the floor.
    DE: Bodenort der Füße kurz vor (nach) ``at_s``. Die tiefsten Füße im Bild sind am Boden.
    """
    lo, hi = (at_s - 0.15, at_s + 0.04) if side < 0 else (at_s - 0.04, at_s + 0.15)
    near = np.arange(np.searchsorted(t, lo, "left"), np.searchsorted(t, hi, "right"))
    if not len(near):
        return None
    lowest = near[np.argmax(body.ankles[near, 1])]
    # Seen last on the way down (or first on the way up), the feet were still in the air.
    # DE: Zuletzt im Fallen (oder zuerst im Steigen) gesehen, waren die Füße noch in der Luft.
    beyond = lowest + side
    if not 0 <= beyond < len(t) or abs(t[beyond] - t[lowest]) > FEET_SEEN_S:
        return None
    return body.floor[lowest]
