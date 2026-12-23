"""Who touched the ball, what they did with it, and where it came down (SPEC §5.8b).

No network is trained for this: the flight of the ball in metres (``flight.py``) says when it
was touched, how high, how fast it left and whether it crossed the net; the skeletons say who
was there. The rules of the game do the rest: the first touch after a serve is the reception,
a touch above the net that sends the ball over is an attack, and so on.
DE: Wer den Ball berührte, was er tat und wo der Ball aufkam. Dafür wird kein Netz trainiert:
der Flug in Metern sagt, wann, wie hoch und wie schnell; die Skelette sagen, wer dort war;
den Rest erledigen die Spielregeln.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from volleytrack.cv.flight import (
    GRAVITY_MPS2,
    MID_COURT,
    Camera,
    FlightParams,
    camera_from_court,
    find_flights,
    sighting_rows,
)
from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, NET_Y_M, Court, CourtMap
from volleytrack.cv.keypoints import KP_MIN_CONF, NUM_KEYPOINTS, foot_points_px

BALL_RADIUS_M = 0.105
DEBUG = False
# Between the women's (2.24 m) and the men's net (2.43 m); the height is not asked for.
# DE: Zwischen Damen- (2,24 m) und Herrennetz (2,43 m); die Höhe wird nicht abgefragt.
NET_TOP_M = 2.35

# What a touch can be (DE: was eine Berührung sein kann).
SERVE, RECEPTION, SET, ATTACK, TIP, BLOCK, DIG, OVER = (
    "serve",
    "reception",
    "set",
    "attack",
    "tip",
    "block",
    "dig",
    "over",
)


@dataclass(frozen=True)
class TouchParams:
    # Two turns this close together are one touch (a set keeps the ball for a moment).
    # DE: Zwei Wenden so kurz nacheinander sind eine Berührung (ein Zuspiel hält den Ball).
    merge_s: float = 0.2
    same_player_s: float = 0.4
    edge_share: float = 0.01
    chain_gap_s: float = 1.6
    fastest_mps: float = 30.0  # in the picture, at mid court: a near ball looks faster
    reach: float = 0.30  # ball to hands or arms, in heights of the person
    person_sigma_m: float = 0.5
    noise_px: float = 5.0
    min_seen: int = 4  # sightings of a flight that is no piece of noise
    high_m: float = 2.15  # a touch above this can be an attack or a block
    attack_mps: float = 10.5  # slower than this over the net: a tip
    block_s: float = 0.45
    block_net_m: float = 1.6
    serve_from_net_m: float = 5.5
    in_margin_m: float = 0.2
    out_margin_m: float = 0.5
    turn_cost: float = 40.0  # a turn that explains less than this is none
    unseen_cost: float = 4.0  # per sighting declared a false ball
    max_false: int = 14  # longer flights are not doubted
    floor_cost: float = 10.0
    fall_s: float = 0.7  # a flight is followed this long to the floor without being seen


@dataclass
class Person:
    """Someone near the ball at a moment (DE: jemand am Ball in einem Moment)."""

    track: int
    x_m: float
    y_m: float
    gap: float  # ball to hands, in heights of the person
    height_px: float


@dataclass
class Touch:
    t_s: float
    place: np.ndarray  # metres
    pixel: np.ndarray
    person: Person | None = None
    kind: str | None = None
    side: int | None = None
    speed_mps: float = 0.0
    sure: bool = True
    others: list[Person] = field(default_factory=list)


@dataclass
class Ending:
    """How the rally ended (DE: wie der Ballwechsel endete).

    ``result``: in | out | block_out (off the block) | touch_out (off another player) | net.
    """

    result: str | None
    t_s: float
    x_m: float
    y_m: float
    winner_side: int | None
    sure: bool


PeopleAt = Callable[[float, np.ndarray], list[Person]]


class PeopleIndex:
    """The tracked people of a video, asked for by time and picture point.

    ``standing_m``: a jumping player's feet project metres too far back, so the place on the
    floor is the nearest to the camera within ``jump_s``: that of the feet when they stood.
    DE: Die verfolgten Personen, abgefragt nach Zeit und Bildpunkt. Die Füße eines springenden
    Spielers liegen projiziert Meter zu weit hinten; genommen wird der kameranächste Ort
    innerhalb von ``jump_s``, also der im Stand.
    """

    def __init__(
        self,
        frame_idx: np.ndarray,
        track_no: np.ndarray,
        boxes: np.ndarray,
        kp: np.ndarray | None,
        court: Court,
        *,
        fps: float,
        look_s: float = 0.08,
        jump_s: float = 0.5,
    ) -> None:
        order = np.argsort(frame_idx, kind="stable")
        self._frames = np.asarray(frame_idx)[order]
        self._tracks = np.asarray(track_no)[order]
        self._boxes = np.asarray(boxes, dtype=np.float64)[order]
        self._kp = None if kp is None else np.asarray(kp)[order]
        self._feet = foot_points_px(self._boxes, self._kp)
        self._court = CourtMap.of(court)
        self._fps = fps
        self._look = max(1, round(look_s * fps))
        self._jump = max(1, round(jump_s * fps))

    def _rows(self, frame: int, around: int) -> slice:
        lo = np.searchsorted(self._frames, frame - around, "left")
        return slice(int(lo), int(np.searchsorted(self._frames, frame + around, "right")))

    def __call__(self, t_s: float, pixel: np.ndarray) -> list[Person]:
        frame = round(t_s * self._fps)
        rows = self._rows(frame, self._look)
        if rows.start == rows.stop:
            return []
        kp = None if self._kp is None else self._kp[rows]
        gaps = ball_gap(np.asarray(pixel, dtype=np.float64), self._boxes[rows], kp)
        around = self._rows(frame, self._jump)
        out = []
        for track in np.unique(self._tracks[rows][gaps < NEAR_GAP]):
            mine = np.flatnonzero(self._tracks[rows] == track)
            best = mine[np.argmin(gaps[mine])]
            feet = self._feet[around][self._tracks[around] == track]
            x_m, y_m = self._court.to_court(feet[np.argmax(feet[:, 1])])[0]
            if not (-3 <= x_m <= COURT_WIDTH_M + 3 and -5 <= y_m <= COURT_LENGTH_M + 5):
                continue
            box = self._boxes[rows][best]
            out.append(
                Person(int(track), float(x_m), float(y_m), float(gaps[best]), box[3] - box[1])
            )
        return out


# People further from the ball than this many body heights are not looked at.
# DE: Personen weiter vom Ball weg als so viele Körperhöhen werden nicht betrachtet.
NEAR_GAP = 0.6


def rally_touches(
    times_s: np.ndarray,
    pixels: np.ndarray,
    court: Court,
    *,
    width_px: float,
    height_px: float,
    people_at: PeopleAt,
    params: TouchParams | None = None,
    camera: Camera | None = None,
) -> tuple[list[Touch], Ending | None]:
    """Touches and ending of one rally from the ball sightings around it.

    ``people_at(t, pixel)`` lists the people on the court near a picture point.
    DE: Berührungen und Ende eines Ballwechsels aus den Ballsichtungen um ihn herum.
    """
    params = params or TouchParams()
    camera = camera or camera_from_court(court, width_px, height_px)
    if camera is None or len(times_s) < 2 * params.min_seen:
        return [], None
    # A ball cut by the edge of the picture is seen in the wrong place.
    # DE: Ein vom Bildrand abgeschnittener Ball wird am falschen Ort gesehen.
    edge = params.edge_share * width_px
    whole = ((pixels > edge) & (pixels < [width_px - edge, height_px - edge])).all(axis=1)
    times_s, pixels = times_s[whole], pixels[whole]
    points = CourtMap.of(court).straighten(pixels)
    chains = _chains(times_s, points, camera, width_px, params)
    best: tuple[list[Touch], Ending | None] = ([], None)
    for chain in chains:
        found = _read_chain(chain, times_s, points, pixels, camera, width_px, people_at, params)
        if len(found[0]) > len(best[0]):
            best = found
    return best


@dataclass
class _Chain:
    """Flights that follow each other, joined at ``nodes`` (times of the turns and ends).

    ``owner`` gives every sighting the index of its flight.
    DE: Aufeinander folgende Flüge, verbunden an ``nodes`` (Zeiten der Wenden und Enden).
    """

    seen: np.ndarray  # indices of the sightings
    owner: np.ndarray
    nodes: np.ndarray


def _chains(times_s, points, camera, width_px, params: TouchParams) -> list[_Chain]:
    flights = find_flights(
        times_s, points, camera, width_px=width_px, params=FlightParams(max_gap_s=params.chain_gap_s)
    )
    # Pieces too short for a flight are the ball in somebody's hands or noise at a turn.
    # DE: Zu kurze Stücke sind der Ball in den Händen oder Rauschen an einer Wende.
    good = [f for f in flights if f.last - f.first + 1 >= params.min_seen]
    groups = _believable(good, times_s, points, camera, params)
    if DEBUG:
        for g in groups: print('  G', [(round(float(times_s[f.first]),2), round(float(times_s[f.last]),2), f.last-f.first+1) for f in g])
    out = []
    for group in groups:
        nodes = [times_s[group[0].first]]
        for one, two in zip(group[:-1], group[1:], strict=True):
            nodes.append((times_s[one.last] + times_s[two.first]) / 2)
        nodes.append(times_s[group[-1].last])
        seen = np.concatenate([np.arange(f.first, f.last + 1) for f in group])
        owner = np.concatenate(
            [np.full(f.last - f.first + 1, k) for k, f in enumerate(group)]
        )
        out.append(_Chain(seen, owner, np.asarray(nodes)))
    return out


def _believable(flights, times_s, points, camera, params: TouchParams) -> list[list]:
    """Rows of flights the ball can have made one after the other, longest first.

    A false ball between two flights is left out when the ball cannot have been there and
    back in time.
    DE: Reihen von Flügen, die der Ball nacheinander gemacht haben kann, längste zuerst. Ein
    falscher Ball zwischen zwei Flügen fällt weg, wenn die Zeit für den Weg nicht reicht.
    """
    shown = camera.project([MID_COURT, MID_COURT + [0, 0, 1.0]])
    fastest = params.fastest_mps * float(np.linalg.norm(shown[1] - shown[0]))
    out = []
    left = list(flights)
    while left:
        size = np.array([f.last - f.first - 3 for f in left], dtype=float)
        total, before = size.copy(), np.full(len(left), -1)
        for k, flight in enumerate(left):
            for j in range(k):
                gap_s = times_s[flight.first] - times_s[left[j].last]
                jump = np.linalg.norm(points[flight.first] - points[left[j].last])
                if gap_s > params.chain_gap_s or jump > fastest * (gap_s + 0.03) + 25:
                    continue
                # Time without the ball speaks against a join, but only a little.
                # DE: Zeit ohne Ball spricht nur wenig gegen eine Verbindung.
                gain = total[j] - 4.0 * gap_s
                if gain > 0 and gain + size[k] > total[k]:
                    total[k], before[k] = gain + size[k], j
        k = int(np.argmax(total))
        row = []
        while k >= 0:
            row.append(k)
            k = before[k]
        out.append([left[k] for k in reversed(row)])
        begin, end = left[row[-1]].first, left[row[0]].last
        left = [f for f in left if f.last < begin or f.first > end]
    return out


def _fit_chain(
    chain: _Chain, times_s, points, camera, width_px, params: TouchParams, at_floor: dict,
    grounded: Sequence[int] = (),
) -> tuple[np.ndarray, float]:
    """Places of all nodes (n, 3): every flight starts where the one before ended.

    ``at_floor``: node → known floor position of the person who touched the ball there.
    DE: Orte aller Knoten: jeder Flug beginnt, wo der vorige endete. ``at_floor``: Knoten →
    Bodenposition der Person, die den Ball dort berührte.
    """
    n = len(chain.nodes)
    noise = params.noise_px * width_px / 1920.0
    t = times_s[chain.seen]
    t0, t1 = chain.nodes[chain.owner], chain.nodes[chain.owner + 1]
    share = np.where(t1 > t0, (t - t0) / np.maximum(t1 - t0, 1e-6), 0.0)
    rise = -0.5 * GRAVITY_MPS2 * (t - t0) * (t - t1)

    prior = np.tile(1.0 / np.square([4.0, 7.0, 1.6]), (n, 1))
    mean = np.tile([MID_COURT[0], MID_COURT[1], 2.0], (n, 1))
    for node, (x_m, y_m) in at_floor.items():
        away = float(np.hypot(x_m - camera.centre[0], y_m - camera.centre[1]))
        prior[node, :2] = 1.0 / (params.person_sigma_m + 0.05 * away) ** 2
        mean[node, :2] = (x_m, y_m)
    for node in grounded:
        prior[node] = 1.0 / np.square([5.0, 9.0, 0.05])
        mean[node] = (MID_COURT[0], MID_COURT[1], BALL_RADIUS_M)

    places = mean.copy()
    weight = np.ones(len(t))
    for _ in range(5):
        ball = (1 - share)[:, None] * places[chain.owner] + share[:, None] * places[chain.owner + 1]
        ball[:, 2] += rise
        depth = np.maximum(camera.depth(ball), 2.0)
        a, b = sighting_rows(camera, points[chain.seen], noise, depth)
        # A wrong sighting must not bend the flight. DE: Fehlsichtungen verbiegen nichts.
        error = np.linalg.norm(np.einsum("nij,nj->ni", a, ball) - b, axis=1)
        weight = 1.0 / np.maximum(1.0, error / 2.0)
        target = b - a[:, :, 2] * rise[:, None]
        normal = np.zeros((3 * n, 3 * n))
        right = np.zeros(3 * n)
        rows = np.zeros((2 * len(t), 3 * n))
        for axis in range(3):
            for row in range(2):
                index = np.arange(len(t)) * 2 + row
                rows[index, 3 * chain.owner + axis] = a[:, row, axis] * (1 - share)
                rows[index, 3 * (chain.owner + 1) + axis] = a[:, row, axis] * share
        heavy = np.repeat(weight, 2)
        normal = (rows * heavy[:, None]).T @ rows + np.diag(prior.ravel())
        right = (rows * heavy[:, None]).T @ target.ravel() + (prior * mean).ravel()
        places = np.linalg.solve(normal, right).reshape(n, 3)
    left = np.linalg.norm((rows @ places.ravel() - target.ravel()).reshape(-1, 2), axis=1)
    cost = np.minimum(left**2, 16.0).sum() + (prior * (places - mean) ** 2).sum()
    return places, float(cost)


def _gap(person: Person) -> float:
    return person.gap


def _speeds(chain: _Chain, places: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Velocity after and before every node (NaN at the open ends).

    DE: Geschwindigkeit nach und vor jedem Knoten (NaN an den offenen Enden).
    """
    dt = np.maximum(np.diff(chain.nodes), 1e-3)
    mean = np.diff(places, axis=0) / dt[:, None]
    after = np.full_like(places, np.nan)
    before = np.full_like(places, np.nan)
    after[:-1] = mean
    after[:-1, 2] += 0.5 * GRAVITY_MPS2 * dt
    before[1:] = mean
    before[1:, 2] -= 0.5 * GRAVITY_MPS2 * dt
    return after, before


def _without(chain: _Chain, node: int) -> _Chain:
    """The chain with the two flights around ``node`` made one (DE: Knoten entfernen)."""
    owner = np.where(chain.owner >= node, chain.owner - 1, chain.owner)
    return _Chain(chain.seen, owner, np.delete(chain.nodes, node))


def _without_flight(chain: _Chain, flight: int) -> _Chain:
    """The chain without one flight and its sightings (DE: ohne einen Flug)."""
    keep = chain.owner != flight
    owner = np.where(chain.owner > flight, chain.owner - 1, chain.owner)[keep]
    nodes = chain.nodes
    if flight == 0:
        nodes = nodes[1:]
    elif flight == len(nodes) - 2:
        nodes = nodes[:-1]
    else:
        middle = (nodes[flight] + nodes[flight + 1]) / 2
        nodes = np.concatenate([nodes[:flight], [middle], nodes[flight + 2 :]])
    return _Chain(chain.seen[keep], owner, nodes)


def _read_chain(chain, times_s, points, pixels, camera, width_px, people_at, params):
    def picture(chain: _Chain, node: int) -> np.ndarray:
        """Where the ball was seen closest in time to a node."""
        k = np.argmin(np.abs(times_s[chain.seen] - chain.nodes[node]))
        return pixels[chain.seen[k]]

    def solve(chain: _Chain):
        around = {k: people_at(t, picture(chain, k)) for k, t in enumerate(chain.nodes)}
        near = {k: [p for p in v if p.gap <= params.reach] for k, v in around.items()}
        floor = {
            k: (p.x_m, p.y_m) for k, v in near.items() for p in [min(v, key=_gap, default=None)] if p
        }
        places, cost = _fit_chain(chain, times_s, points, camera, width_px, params, floor)
        return around, near, floor, places, cost

    # Turns that nobody, no floor and no net can explain are no touches, unless the ball
    # clearly turned there: then somebody touched it whom the camera did not see.
    # DE: Wenden, die weder Person noch Boden noch Netz erklären, sind keine Berührungen, außer
    # der Ball dreht dort deutlich: dann sah die Kamera die Person nicht.
    around, near, floor, places, cost = solve(chain)
    while True:
        odd = [k for k in range(1, len(chain.nodes) - 1) if not near[k] and places[k, 2] > 0.6]
        tries = [(_without(chain, k), params.turn_cost) for k in odd]
        # A false ball for a moment bends all flights around it: better without it.
        # DE: Ein kurzer falscher Ball verbiegt alle Flüge um ihn herum: besser ohne ihn.
        seen = np.bincount(chain.owner, minlength=len(chain.nodes) - 1)
        if len(seen) > 1:
            tries += [
                (_without_flight(chain, k), -params.unseen_cost * count)
                for k, count in enumerate(seen)
                if count <= params.max_false
            ]
        solved = [(solve(shorter), allowed, shorter) for shorter, allowed in tries]
        if not solved:
            break
        best, allowed, shorter = min(solved, key=lambda item: item[0][-1] - item[1])
        if best[-1] > cost + allowed:
            break
        chain = shorter
        around, near, floor, places, cost = best

    after, before = _speeds(chain, places)
    grounded = None
    for k in range(1, len(chain.nodes)):
        standing = {node: spot for node, spot in floor.items() if node != k}
        tried, tried_cost = _fit_chain(
            chain, times_s, points, camera, width_px, params, standing, [k]
        )
        v_out, v_in = _speeds(chain, tried)
        if grounded is None and v_in[k, 2] < -2.5 and tried_cost < cost + params.floor_cost:
            grounded = k
        if DEBUG: print('   ?', round(chain.nodes[k],2), 'cost', round(cost,1), '->', round(tried_cost,1), tried[k].round(1), 'in', v_in[k].round(1), 'out', v_out[k].round(1), 'was', places[k].round(1), [round(p.gap,2) for p in near[k]])
    if grounded is not None:
        # The rally is over; what the ball does later must not bend the last flights.
        # DE: Der Ballwechsel ist vorbei; späteres darf die letzten Flüge nicht verbiegen.
        keep = chain.owner < grounded
        chain = _Chain(chain.seen[keep], chain.owner[keep], chain.nodes[: grounded + 1])
        floor = {node: spot for node, spot in floor.items() if node < grounded}
        around = {node: found for node, found in around.items() if node < grounded}
        places, cost = _fit_chain(
            chain, times_s, points, camera, width_px, params, floor, [grounded]
        )
        after, before = _speeds(chain, places)
    touches: list[Touch] = []
    for k in range(len(chain.nodes)):
        found = around.get(k)
        if not found:
            continue
        person = min(found, key=lambda p: p.gap + 0.03 * abs(p.y_m - places[k, 1]))
        out = after[k] if np.isfinite(after[k, 0]) else np.zeros(3)
        touch = Touch(
            t_s=float(chain.nodes[k]),
            place=places[k],
            pixel=picture(chain, k),
            person=person,
            side=int(person.y_m >= NET_Y_M),
            speed_mps=float(np.linalg.norm(out)),
            sure=person.gap <= params.reach,
            others=[p for p in found if p is not person],
        )
        last = touches[-1] if touches else None
        rival = _joust(touch, last, params)
        if rival is not None:
            # Two players at the net on one ball: the side that had it attacks, the other blocks.
            # DE: Zwei am Netz an einem Ball: wer ihn hatte, greift an, der andere blockt.
            touches.append(replace(touch, person=rival, side=last.side, others=[person]))
            touch.t_s += JOUST_S
            touches.append(touch)
            continue
        gap = touch.t_s - last.t_s if last else np.inf
        if gap <= params.merge_s and last.side == touch.side or (
            gap <= params.same_player_s and last.person.track == person.track
        ):
            last.speed_mps = touch.speed_mps
            continue
        touches.append(touch)

    ending = _ending(chain, places, after, touches, params)
    touches = _name_touches(touches, ending, params)
    return touches, ending


# A block that meets the attack in the same moment is noted this much later.
# DE: Ein Block im selben Moment wie der Angriff wird so viel später notiert.
JOUST_S = 0.05


def _joust(touch: Touch, last: Touch | None, params: TouchParams) -> Person | None:
    """The attacker of a ball that attacker and blocker touch together, else None.

    DE: Der Angreifer eines Balls, den Angreifer und Blocker gemeinsam berühren, sonst None.
    """
    if last is None or last.side == touch.side or touch.place[2] < params.high_m:
        return None
    if abs(last.person.y_m - NET_Y_M) >= params.serve_from_net_m:
        return None
    if abs(touch.person.y_m - NET_Y_M) > params.block_net_m:
        return None
    rivals = [
        p
        for p in touch.others
        if int(p.y_m >= NET_Y_M) == last.side and abs(p.y_m - NET_Y_M) <= params.block_net_m + 1.0
    ]
    return min(rivals, key=lambda p: p.gap, default=None)


def _court_status(x_m: float, y_m: float, params: TouchParams) -> str | None:
    outside = max(-x_m, x_m - COURT_WIDTH_M, -y_m, y_m - COURT_LENGTH_M)
    if outside <= params.in_margin_m:
        return "in"
    return "out" if outside >= params.out_margin_m else None


def _ending(chain, places, after, touches, params: TouchParams) -> Ending | None:
    """The first time the ball is on the floor after the last touch.

    DE: Der erste Bodenkontakt nach der letzten Berührung.
    """
    if not touches:
        return None
    last = touches[-1]
    n = len(chain.nodes)
    for k in range(n):
        t = chain.nodes[k]
        if t <= last.t_s + 0.05:
            continue
        if places[k, 2] < 0.45:
            return _judge(t, places[k], touches, True, params)
    # Lost before the floor: follow the last flight down.
    # DE: Vor dem Boden verloren: dem letzten Flug nach unten folgen.
    dt = chain.nodes[-1] - chain.nodes[-2]
    speed = after[-2] - [0, 0, GRAVITY_MPS2 * dt]
    height = max(places[-1, 2] - BALL_RADIUS_M, 0.0)
    fall_s = (speed[2] + np.sqrt(speed[2] ** 2 + 2 * GRAVITY_MPS2 * height)) / GRAVITY_MPS2
    if fall_s > params.fall_s or chain.nodes[-1] - last.t_s < 0.1:
        return None
    down = places[-1] + speed * fall_s
    return _judge(chain.nodes[-1] + fall_s, down, touches, False, params)


def _judge(t_s, place, touches: Sequence[Touch], seen: bool, params) -> Ending:
    last = touches[-1]
    status = _court_status(place[0], place[1], params)
    side = int(place[1] >= NET_Y_M)
    winner = None
    if status == "in":
        winner = 1 - side
    elif status == "out" and last.side is not None:
        winner = 1 - last.side
    return Ending(status, float(t_s), float(place[0]), float(place[1]), winner, seen)


def _name_touches(touches: list[Touch], ending: Ending | None, params) -> list[Touch]:
    """Give every touch its name by the rules of the game.

    DE: Jeder Berührung nach den Spielregeln ihren Namen geben.
    """
    if not touches:
        return touches
    # The serve is the last touch before the ball first crosses the net; what comes before
    # it is the toss. DE: Der Aufschlag ist die letzte Berührung vor der ersten Netzüberquerung.
    first = next(
        (k for k in range(len(touches) - 1) if touches[k].side != touches[k + 1].side),
        0,
    )
    served = abs(touches[first].person.y_m - NET_Y_M) >= params.serve_from_net_m
    if served:
        touches = touches[first:]
        touches[0].kind = SERVE
    count = 0
    arrived_from: Touch | None = touches[0] if served else None
    for k in range(1 if served else 0, len(touches)):
        touch = touches[k]
        prev = touches[k - 1] if k else None
        crossed_in = prev is not None and prev.side != touch.side
        if crossed_in or prev is None or prev.kind == BLOCK:
            count = 0
            arrived_from = prev
        following = touches[k + 1] if k + 1 < len(touches) else None
        if following is not None:
            goes_over = following.side != touch.side
        else:
            goes_over = ending is not None and int(ending.y_m >= NET_Y_M) != touch.side
        high = touch.place[2] >= params.high_m
        from_net = abs(touch.person.y_m - NET_Y_M)
        if (
            crossed_in
            and prev.kind in (ATTACK, TIP, OVER, SET)
            and touch.t_s - prev.t_s <= params.block_s
            and from_net <= params.block_net_m
            and high
        ):
            touch.kind = BLOCK
            count = 0
            continue
        count += 1
        if goes_over and high and (count > 1 or from_net <= 3.5):
            touch.kind = ATTACK if touch.speed_mps >= params.attack_mps else TIP
        elif count == 1:
            touch.kind = RECEPTION if arrived_from and arrived_from.kind == SERVE else DIG
        elif goes_over:
            touch.kind = OVER
        else:
            touch.kind = SET
    if ending is not None:
        last = touches[-1]
        if ending.result == "out" and last.kind == BLOCK:
            ending.result = "block_out"
        elif ending.result == "out" and last.kind in (RECEPTION, DIG, SET):
            ending.result = "touch_out"
        elif (
            ending.result == "in"
            and last.kind in (SERVE, ATTACK, TIP, OVER)
            and int(ending.y_m >= NET_Y_M) == last.side
        ):
            ending.result = "net"
    return touches


# COCO: elbows and wrists, then shoulders for a ball on the chest or the head.
# DE: COCO: Ellbogen und Handgelenke, dann Schultern und Nase.
ARMS = (7, 8, 9, 10)
HEAD = (0, 5, 6)


def ball_gap(pixel: np.ndarray, boxes: np.ndarray, kp: np.ndarray | None) -> np.ndarray:
    """Distance from the ball to the arms (or head) of every person, in body heights.

    The hands reach beyond the wrists, so the forearm is drawn out by half its length.
    DE: Abstand vom Ball zu Armen (oder Kopf) jeder Person, in Körperhöhen. Die Hände reichen
    über die Handgelenke hinaus, daher wird der Unterarm um die Hälfte verlängert.
    """
    boxes = np.asarray(boxes, dtype=np.float64)
    height = np.maximum(boxes[:, 3] - boxes[:, 1], 1.0)
    # Without a skeleton: the upper half of the box. DE: Ohne Skelett: obere Boxhälfte.
    low = boxes[:, 1] + 0.5 * height
    dx = np.maximum(np.maximum(boxes[:, 0] - pixel[0], pixel[0] - boxes[:, 2]), 0)
    dy = np.maximum(np.maximum(boxes[:, 1] - pixel[1], pixel[1] - low), 0)
    out = np.hypot(dx, dy) + 0.08 * height
    if kp is None:
        return out / height
    points = np.asarray(kp, dtype=np.float64).reshape(-1, NUM_KEYPOINTS, 3)
    for elbow, wrist in ((7, 9), (8, 10)):
        ok = (points[:, elbow, 2] >= KP_MIN_CONF) & (points[:, wrist, 2] >= KP_MIN_CONF)
        a = points[:, elbow, :2]
        b = a + 1.5 * (points[:, wrist, :2] - a)
        along = b - a
        share = ((pixel - a) * along).sum(axis=1) / np.maximum((along**2).sum(axis=1), 1e-6)
        nearest = a + np.clip(share, 0, 1)[:, None] * along
        out = np.where(ok, np.minimum(out, np.linalg.norm(nearest - pixel, axis=1)), out)
    for joint in (*ARMS, *HEAD):
        ok = points[:, joint, 2] >= KP_MIN_CONF
        out = np.where(
            ok, np.minimum(out, np.linalg.norm(points[:, joint, :2] - pixel, axis=1)), out
        )
    return out / height
