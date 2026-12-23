"""Who played the ball at every turn of its flight, by the rules of volleyball (SPEC §5.8b).

One turn alone is often unclear: three people stand around the ball, or it might have been the
floor. The rules decide between the readings: three touches per side, nobody twice in a row, a
block does not count, the serve comes from behind the court and has to cross the net. Every
reading of the whole rally gets a cost and the cheapest wins; a rule broken costs a lot but is
not impossible, because sightings are missing or false now and then.
DE: Wer den Ball bei jeder Wende spielte, nach den Volleyballregeln. Eine einzelne Wende ist oft
unklar. Die Regeln entscheiden: drei Berührungen je Seite, niemand zweimal nacheinander, der
Block zählt nicht, der Aufschlag kommt von hinten und muss übers Netz. Jede Lesart des ganzen
Ballwechsels bekommt Kosten, die billigste gewinnt; ein Regelbruch ist teuer, nicht unmöglich.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

import numpy as np

from volleytrack.cv.geometry import COURT_LENGTH_M, NET_Y_M


@dataclass(frozen=True)
class RuleParams:
    beam: int = 80
    reach: float = 0.2  # a gap to the hands this large costs 1
    far_m: float = 2.5  # the ball this far from the player along the court costs 1
    far_most: float = 4.0
    gap_most: float = 3.0
    skip: float = 5.0  # a clear turn that was no touch
    unseen: float = 4.0  # somebody the camera does not see
    wrong_way: float = 2.0
    before: float = 4.0  # a turn before the serve
    toss: float = 0.8  # the same at the hands of somebody behind the court
    served_mps: float = 7.0
    serve_low_m: float = 1.2  # nobody serves from below this
    low_serve: float = 4.0
    over_net_m: float = 2.5
    unseen_from_net_m: float = 4.0
    toss_fits: float = 3.0
    unseen_serve: float = 3.0
    no_serve: float = 5.0  # the rally is seen only from later on
    not_over: float = 5.0  # a serve that the own side touches next
    fourth: float = 6.0
    hard_own: float = 3.0  # a ball hit hard from above, touched next by the own side
    hard_mps: float = 14.0
    twice: float = 5.0
    held_s: float = 0.4  # the same player this soon: still the same touch
    held: float = 0.3
    joust: float = 0.7
    hidden_attack: float = -0.5
    after: float = 2.0  # a turn in the air after the end
    over_s: float = 3.0  # a dead ball is picked up and put away soon
    plays_on: float = 2.0  # every second the ball is still thrown about after that
    no_floor: float = 1.5
    no_play: float = 25.0  # a whole rally without a touch
    floor_unit: float = 12.0  # so much worse a flight costs 1 when it has to end on the floor
    fall_mps: float = 2.5
    like_floor: float = 2.0  # a touch where the ball moves just as if it had bounced
    bounce: float = 0.85  # the ball leaves the floor slower than it came
    high_m: float = 2.15
    block_s: float = 0.6
    block_net_m: float = 2.0
    attack_net_m: float = 4.5
    serve_from_net_m: float = 7.0
    delay_s: float = 0.05  # a block in the same moment as the attack is noted this much later


@dataclass
class Person:
    """Someone near the ball at a moment (DE: jemand am Ball in einem Moment)."""

    track: int
    x_m: float
    y_m: float
    gap: float  # ball to hands, in heights of the person
    height_px: float
    side: int = 0  # 0: y < 9 m, by where they mostly stand: at the net the feet cannot tell

    @property
    def from_net_m(self) -> float:
        return abs(self.y_m - NET_Y_M)


@dataclass
class Contact:
    """A turn of the flight (DE: eine Wende im Flug).

    ``place`` comes from the flight alone; ``floor_cost`` is how much worse the flight gets
    when the ball was on the floor here, ``speed_in``/``speed_out`` belong to that case.
    """

    t_s: float
    place: np.ndarray
    people: list[Person]
    floor_cost: float
    held_y_m: float  # the same place when the flight is held to the person closest in the picture
    speed_in: np.ndarray
    speed_out: np.ndarray
    leaves: np.ndarray  # speed after the turn, from the flight alone
    weight: float = 1.0  # how clearly the ball turned here


@dataclass(frozen=True)
class Play:
    contact: int
    person: Person | None
    side: int
    role: str  # serve | touch | block
    delay_s: float = 0.0
    cost: float = 0.0  # what this step added to the reading

    @property
    def confidence(self) -> float:
        """0 to 1: how well the player and the rules fit this touch (DE: Sicherheit 0 bis 1)."""
        return float(np.clip(1.0 - self.cost / 6.0, 0.05, 1.0))


@dataclass(frozen=True)
class Reading:
    """One reading of the rally so far (DE: eine Lesart des bisherigen Ballwechsels)."""

    cost: float = 0.0
    plays: tuple[Play, ...] = field(default=())
    phase: str = "before"  # before | live | over
    count: int = 0  # touches of the side that has the ball; -1: not known
    floor: int | None = None


def read_rally(contacts: Sequence[Contact], params: RuleParams | None = None) -> Reading:
    """The cheapest reading of a rally (DE: die billigste Lesart eines Ballwechsels)."""
    params = params or RuleParams()
    readings = [Reading()]
    for k, contact in enumerate(contacts):
        grown = [new for old in readings for new in _next(old, k, contact, contacts, params)]
        grown.sort(key=lambda r: r.cost)
        readings = _different(grown, params.beam)
    ends = {"over": 0.0, "live": params.no_floor, "before": params.no_play}
    return min((replace(r, cost=r.cost + ends[r.phase]) for r in readings), key=lambda r: r.cost)


def _different(readings: list[Reading], most: int) -> list[Reading]:
    """The best reading of each state: what follows depends on nothing else.

    DE: Die beste Lesart je Zustand: das Weitere hängt nur von ihm ab.
    """
    out: dict[tuple, Reading] = {}
    for r in readings:
        last = r.plays[-1] if r.plays else None
        who = None if last is None else (last.side, last.role, last.contact, _track(last.person))
        out.setdefault((r.phase, r.count, who), r)
    return list(out.values())[:most]


def _track(person: Person | None) -> int | None:
    return None if person is None else person.track


def _next(old: Reading, k: int, contact: Contact, contacts, params: RuleParams):
    if old.phase == "over":
        # Only people turn a ball in the air. DE: In der Luft wenden den Ball nur Menschen.
        cost = params.after if contact.place[2] > 1.0 else 0.2 * params.after
        since = max(contacts[k - 1].t_s, contacts[old.floor].t_s + params.over_s)
        cost += params.plays_on * max(contact.t_s - since, 0.0)
        yield replace(old, cost=old.cost + cost)
        return
    if old.phase == "before":
        behind = [p for p in contact.people if p.from_net_m >= params.serve_from_net_m]
        # Somebody behind the court is often in the picture near the ball; it is in their hands
        # only when the ball is there too.
        # DE: Hinter dem Feld steht oft jemand im Bild nahe am Ball; in den Händen hat er ihn
        # nur, wenn auch der Ball dort ist.
        held = any(_player_cost(p, contact, params) <= params.toss_fits for p in behind)
        yield replace(old, cost=old.cost + (params.toss if held else params.before))
        for person in behind:
            cost = old.cost + _player_cost(person, contact, params, 2 * params.far_m)
            cost += params.low_serve * (contact.place[2] < params.serve_low_m)
            yield Reading(
                cost, (Play(k, person, person.side, "serve", 0.0, cost - old.cost),), "live", 0
            )
        yield from _unseen_serve(old, k, contact, params)
        old = replace(old, cost=old.cost + params.no_serve, phase="live", count=-1)
    else:
        yield replace(old, cost=old.cost + params.skip * contact.weight)
        yield from _on_floor(old, k, contact, params)
    for person in contact.people:
        yield _touched(old, k, contact, person, person.side, contacts, params)
    for side in (0, 1):
        yield _touched(old, k, contact, None, side, contacts, params)
    yield from _joust(old, k, contact, params)


def _unseen_serve(old: Reading, k: int, contact: Contact, params: RuleParams):
    """A serve by somebody the camera does not show (DE: Aufschlag von jemand Unsichtbarem)."""
    y_m, speed_mps = contact.place[1], contact.leaves[1]
    cost, ago_s = old.cost + params.unseen_serve, 0.0
    if np.isfinite(speed_mps) and abs(speed_mps) >= params.served_mps:
        side = int(speed_mps < 0)
        before_net_m = (y_m - NET_Y_M) * (1 if side else -1)
        if k == 0 and before_net_m > -params.over_net_m:
            # First seen on its way over the net. DE: Erst auf dem Weg übers Netz gesehen.
            flown_m = abs(y_m - side * COURT_LENGTH_M)
            ago_s = min(flown_m / abs(speed_mps), 1.0)
        elif before_net_m < params.unseen_from_net_m:
            return
    elif abs(y_m - NET_Y_M) >= params.serve_from_net_m:
        side = int(y_m >= NET_Y_M)
    else:
        return
    play = Play(k, None, side, "serve", -ago_s, params.unseen_serve)
    yield Reading(cost, (play,), "live", 0)


def _player_cost(
    person: Person, contact: Contact, params: RuleParams, far_m: float | None = None
) -> float:
    far = min(abs(y_m - person.y_m) for y_m in (contact.place[1], contact.held_y_m))
    far /= far_m or params.far_m
    return min((person.gap / params.reach) ** 2, params.gap_most) + min(far**2, params.far_most)


def _touched(old, k, contact, person, side, contacts, params: RuleParams) -> Reading:
    if person is None:
        wrong = max((NET_Y_M - contact.place[1]) * (1 if side else -1), 0.0) / params.far_m
        cost = params.unseen + min(wrong**2, params.far_most)
        # A hard ball flies away from the side of whoever hit it.
        # DE: Ein harter Ball fliegt von der Seite weg, auf der er geschlagen wurde.
        away_mps = contact.leaves[1] * (-1 if side else 1)
        if np.isfinite(away_mps) and away_mps < -params.served_mps:
            cost += params.wrong_way
    else:
        cost = _player_cost(person, contact, params)
    if np.isfinite(contact.speed_out[2]):
        # People play a ball up or away, they seldom let it hop on like the floor does.
        # DE: Menschen spielen den Ball hoch oder weg, selten springt er weiter wie vom Boden.
        cost += max(params.like_floor * (1.0 - floor_reading(contact, params)), 0.0)
    last = old.plays[-1] if old.plays else None
    since = np.inf if last is None else contact.t_s - contacts[last.contact].t_s
    same = person is not None and last is not None and _track(last.person) == person.track
    if same and since <= params.held_s:
        return replace(old, cost=old.cost + cost + params.held)
    role, count = "touch", old.count
    if last is None or last.side != side:
        count = 1 if last is not None else -1
        if since <= params.block_s and _blocks(last, contact, contacts, person, params):
            role, count = "block", 0
    else:
        before = contacts[last.contact]
        if last.role == "serve":
            cost += params.not_over
        elif np.linalg.norm(before.leaves) >= params.hard_mps and before.place[2] >= params.high_m:
            cost += params.hard_own
        if same and last.role != "block":
            cost += params.twice
        if count >= 0:
            count += 1
        if count > 3:
            cost += params.fourth
    play = Play(k, person, side, role, 0.0, cost)
    return Reading(old.cost + cost, (*old.plays, play), "live", count)


def _blocks(last, contact, contacts, person, params: RuleParams) -> bool:
    return (
        person is not None
        and last is not None
        and last.role == "touch"
        and contacts[last.contact].place[2] >= params.high_m - 0.2
        and person.from_net_m <= params.block_net_m
        and contact.place[2] >= params.high_m - 0.2
        and (last.person is None or last.person.from_net_m <= params.attack_net_m)
    )


def _joust(old, k, contact, params: RuleParams):
    """Attack and block in one moment (DE: Angriff und Block im selben Moment)."""
    last = old.plays[-1] if old.plays else None
    if last is None or contact.place[2] < params.high_m - 0.2:
        return
    if old.count == 2 and last.role == "touch":
        # A ball set high at the net and stopped there by the other side was hit first, even
        # if the block hides the attacker. DE: Ein ans Netz gestellter Ball, den die andere
        # Seite dort stoppt, wurde vorher geschlagen, auch wenn der Block den Angreifer verdeckt.
        for two in contact.people:
            if two.side == last.side or two.from_net_m > params.block_net_m:
                continue
            cost = _player_cost(two, contact, params)
            plays = (
                Play(k, None, last.side, "touch", 0.0, params.unseen / 2),
                Play(k, two, two.side, "block", params.delay_s, cost),
            )
            cost += old.cost + params.hidden_attack
            yield Reading(cost, (*old.plays, *plays), "live", 0)
    for one in contact.people:
        if one.from_net_m > params.block_net_m + 1.0:
            continue
        if last.role == "serve" and one.side == last.side:
            continue
        if last.person is not None and one.track == last.person.track:
            continue
        for two in contact.people:
            if two.side == one.side or two.from_net_m > params.block_net_m:
                continue
            cost = params.joust + (one.gap / params.reach) ** 2 / 2
            cost += (two.gap / params.reach) ** 2 / 2
            cost += params.fourth if one.side == last.side and old.count >= 3 else 0.0
            plays = (
                Play(k, one, one.side, "touch", 0.0, cost),
                Play(k, two, two.side, "block", params.delay_s, cost),
            )
            yield Reading(old.cost + cost, (*old.plays, *plays), "live", 0)


def _on_floor(old, k, contact, params: RuleParams):
    """The ball comes down here and the rally is over (DE: der Ball kommt hier auf)."""
    cost = floor_reading(contact, params)
    if old.plays and np.isfinite(cost):
        yield replace(old, cost=old.cost + cost, phase="over", floor=k)


def floor_reading(contact: Contact, params: RuleParams) -> float:
    """How badly the turn fits a ball on the floor (DE: wie schlecht die Wende zum Boden passt)."""
    down, up = contact.speed_in, contact.speed_out
    if not np.isfinite(down[2]) or down[2] > -params.fall_mps:
        return np.inf
    cost = max(contact.floor_cost, 0.0) / params.floor_unit
    if np.isfinite(up[2]):
        # A ball that leaves faster than it came was played, not bounced.
        # DE: Ein Ball, der schneller geht als er kam, wurde gespielt, nicht vom Boden geprellt.
        cost += 8.0 * max(up[2] / -down[2] - params.bounce, 0.0) / 0.2
        turned = np.linalg.norm(up[:2] - down[:2]) / max(np.linalg.norm(down[:2]), 3.0)
        cost += 2.0 * max(turned - 0.7, 0.0)
    return cost
