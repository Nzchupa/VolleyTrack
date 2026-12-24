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

from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, NET_Y_M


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
    slow_unit: float = 2.0  # so much slower than served_mps costs 1, twice as much 4
    slow_most: float = 4.0
    bounced: float = 1.0  # a turn before the serve that fits the floor this well costs little
    over_net_m: float = 2.5
    unseen_from_net_m: float = 4.0
    toss_fits: float = 3.0
    unseen_serve: float = 4.0
    server_there: float = 1.5  # so much less when somebody stands behind that end line
    on_its_way: float = 1.0  # so much more when the hit itself was not seen
    still_there: float = 4.0  # the ball is in the hands of the server again
    others_there: float = 1.5  # so much more when the ball is in the hands of others
    served_unit: float = 12.0  # so much worse a flight costs 1 when it has to be a serve
    # A serve is in the air this long before the other side touches it.
    # DE: So lange fliegt ein Aufschlag, bis die andere Seite ihn berührt.
    serve_flight_s: tuple[float, float] = (0.8, 1.9)
    net_serve_s: float = 0.6  # nor is it on the floor sooner than this
    serve_early_s: float = 0.15  # so much earlier costs 1, twice as much 4
    serve_late_s: float = 0.4
    serve_flight_most: float = 4.0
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
    beside_m: float = 1.0  # the service zone is as wide as the court, the calibration is not exact
    cut_from_net_m: float = 5.0  # the same for somebody whose feet the picture cuts off
    run_from_net_m: float = 9.0  # behind the end line a moment before the hit
    cut_behind_m: float = 0.5  # who is taken to stand this far behind the end line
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
    # The edge of the picture hides the feet, so they stand nearer to the camera than it seems.
    # DE: Der Bildrand verdeckt die Füße, also steht die Person näher an der Kamera.
    feet_cut: bool = False
    # Along the court a moment before, not yet in the air (DE: kurz davor, noch vor dem Sprung).
    came_from_y_m: float | None = None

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
    # How much worse the flight fits when somebody served here behind the end line of each half.
    # DE: Wie viel schlechter der Flug passt, wenn hier hinter der Grundlinie jeder Hälfte
    # aufgeschlagen wurde.
    served_cost: tuple[float, float] = (np.inf, np.inf)
    # How fast it then flew away from each end line (DE: wie schnell er dann von dort wegflog).
    served_mps: tuple[float, float] = (np.inf, np.inf)
    # Who stands behind each end line near the ball, hands at it or not.
    # DE: Wer hinter jeder Grundlinie nahe am Ball steht, Hände am Ball oder nicht.
    servers: tuple[Person | None, Person | None] = (None, None)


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
        # After a serve alone it is more likely that the real rally is still to come.
        # DE: Nach einem bloßen Aufschlag kommt der echte Ballwechsel eher erst noch.
        cost = params.after if len(old.plays) > 1 else params.before * min(contact.weight, 1.0)
        cost *= 1.0 if contact.place[2] > 1.0 else 0.2
        since = max(contacts[k - 1].t_s, contacts[old.floor].t_s + params.over_s)
        cost += params.plays_on * max(contact.t_s - since, 0.0)
        yield replace(old, cost=old.cost + cost)
        return
    if old.phase == "before":
        behind = [p for p in contact.people if _may_serve(p, params)]
        # Somebody behind the court is often in the picture near the ball; it is in their hands
        # only when the ball is there too.
        # DE: Hinter dem Feld steht oft jemand im Bild nahe am Ball; in den Händen hat er ihn
        # nur, wenn auch der Ball dort ist.
        # A tossed ball does not fly off into the court, and servers like to bounce the ball.
        # DE: Ein Aufwurf fliegt nicht ins Feld; Aufschläger prellen den Ball gern vorher.
        near = [p for p in behind if _player_cost(p, contact, params) <= params.toss_fits]
        held = any(_slow_serve(contact.served_mps[p.side], params) > 0.0 for p in near)
        held = held or floor_reading(contact, params) <= params.bounced
        # The first sighting is no turn at all: the ball only comes into view there. Not so when
        # another turn before the serve follows: then it was one after all.
        # DE: Die erste Sichtung ist keine Wende: dort kommt der Ball nur ins Bild. Folgt vor dem
        # Aufschlag noch eine Wende, war sie doch eine.
        wait = params.toss if held or k == 0 else params.before * min(contact.weight, 1.0)
        if k == 1 and not held and not near:
            wait += params.before - params.toss
        yield replace(old, cost=old.cost + wait)
        for person in behind:
            person = _server_place(person, params)
            cost = old.cost + _server_cost(person, contact, params)
            cost += _slow_serve(contact.served_mps[person.side], params)
            low_m = params.serve_low_m - contact.place[2]
            cost += params.low_serve * (1.0 + low_m) if low_m > 0 else 0.0
            yield Reading(
                cost, (Play(k, person, person.side, "serve", 0.0, cost - old.cost),), "live", 0
            )
        yield from _unseen_serve(old, k, contact, params)
        old = replace(old, cost=old.cost + params.no_serve, phase="live", count=-1)
    else:
        cost = params.skip * contact.weight
        if old.plays:
            cost += _still_held(old.plays[-1], contact, params)
        yield replace(old, cost=old.cost + cost)
        yield from _on_floor(old, k, contact, contacts, params)
    for person in contact.people:
        yield _touched(old, k, contact, person, person.side, contacts, params)
    for side in (0, 1):
        yield _touched(old, k, contact, None, side, contacts, params)
    yield from _joust(old, k, contact, params)


def _unseen_serve(old: Reading, k: int, contact: Contact, params: RuleParams):
    """A serve by somebody the camera does not show (DE: Aufschlag von jemand Unsichtbarem)."""
    y_m, speed_mps = contact.place[1], contact.leaves[1]
    if not np.isfinite(speed_mps):
        return
    # Hardly a serve if somebody in the court has the ball in their hands.
    # DE: Kaum ein Aufschlag, wenn jemand im Feld den Ball in den Händen hat.
    taken = any(p.gap <= params.reach and not _may_serve(p, params) for p in contact.people)
    for side, worse in enumerate(contact.served_cost):
        person = contact.servers[side]
        cost = params.unseen_serve + params.others_there * taken
        cost -= params.server_there * (person is not None)
        extra = max(worse, 0.0) / params.served_unit
        extra += _slow_serve(contact.served_mps[side], params)
        if np.isfinite(extra):
            play = Play(k, person, side, "serve", 0.0, cost + extra)
            yield Reading(old.cost + cost + extra, (play,), "live", 0)
        before_net_m = (y_m - NET_Y_M) * (1 if side else -1)
        away_mps = -speed_mps if side else speed_mps
        if k == 0 and away_mps >= params.served_mps and before_net_m > -params.over_net_m:
            # First seen on its way over the net. DE: Erst auf dem Weg übers Netz gesehen.
            ago_s = min(abs(y_m - side * COURT_LENGTH_M) / away_mps, 1.0)
            cost = params.unseen_serve + params.on_its_way
            cost -= params.server_there * (person is not None)
            play = Play(k, person, side, "serve", -ago_s, cost)
            yield Reading(old.cost + cost, (play,), "live", 0)


def _serve_flight(last: Play, contact: Contact, contacts, params: RuleParams) -> float:
    """Cost of a serve that took too short or too long (DE: zu kurzer oder langer Flug)."""
    flown_s = contact.t_s - contacts[last.contact].t_s - last.delay_s
    early = max(params.serve_flight_s[0] - flown_s, 0.0) / params.serve_early_s
    late = max(flown_s - params.serve_flight_s[1], 0.0) / params.serve_late_s
    return min(early**2 + late**2, params.serve_flight_most)


def _still_held(last: Play, contact: Contact, params: RuleParams) -> float:
    """The server has the ball again: that was the toss, not the serve.

    DE: Der Aufschläger hat den Ball wieder: das war der Aufwurf, nicht der Aufschlag.
    """
    if last.role != "serve" or last.person is None:
        return 0.0
    hands = [p.gap for p in contact.people if p.track == last.person.track]
    return params.still_there * any(gap <= params.reach for gap in hands)


def _may_serve(person: Person, params: RuleParams) -> bool:
    """Whether they stand in the service zone (DE: ob jemand in der Aufschlagzone steht)."""
    if not -params.beside_m <= person.x_m <= COURT_WIDTH_M + params.beside_m:
        return False
    least = params.cut_from_net_m if person.feet_cut else params.serve_from_net_m
    return person.from_net_m >= least or _ran_in(person, params)


def _ran_in(person: Person, params: RuleParams) -> bool:
    """Behind the end line a moment before (DE: kurz davor noch hinter der Grundlinie)."""
    y_m = person.came_from_y_m
    if y_m is None or int(y_m >= NET_Y_M) != person.side:
        return False
    return abs(y_m - NET_Y_M) >= params.run_from_net_m


def _server_place(person: Person, params: RuleParams) -> Person:
    """The server where they hit the ball, as well as that can be told.

    DE: Der Aufschläger dort, wo er den Ball traf, soweit bestimmbar.
    """
    away = 1 if person.side else -1
    if person.feet_cut:
        return replace(person, y_m=NET_Y_M + away * (NET_Y_M + params.cut_behind_m))
    if person.from_net_m < NET_Y_M and _ran_in(person, params):
        return replace(person, y_m=NET_Y_M + away * NET_Y_M)
    return person


def _slow_serve(away_mps: float, params: RuleParams) -> float:
    """Cost of a ball that hardly leaves the end line (DE: Ball, der kaum wegfliegt)."""
    if np.isnan(away_mps):
        return 0.0
    return min((max(params.served_mps - away_mps, 0.0) / params.slow_unit) ** 2, params.slow_most)


def _server_cost(person: Person, contact: Contact, params: RuleParams) -> float:
    """Like ``_player_cost``, but the flight may be told that this was a serve.

    DE: Wie ``_player_cost``, aber der Flug darf wissen, dass dies ein Aufschlag war.
    """
    cost = _player_cost(person, contact, params, 2 * params.far_m)
    fits = max(contact.served_cost[person.side], 0.0) / params.served_unit
    return min(cost, min((person.gap / params.reach) ** 2, params.gap_most) + fits)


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
        if last is not None and last.role == "serve":
            cost += _serve_flight(last, contact, contacts, params)
            if person is None:
                cost += _still_held(last, contact, params)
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


def _on_floor(old, k, contact, contacts, params: RuleParams):
    """The ball comes down here and the rally is over (DE: der Ball kommt hier auf)."""
    cost = floor_reading(contact, params)
    if old.plays and old.plays[-1].role == "serve":
        # Not even a serve into the net is down at once.
        # DE: Nicht einmal ein Netzaufschlag ist sofort am Boden.
        flown_s = contact.t_s - contacts[old.plays[-1].contact].t_s - old.plays[-1].delay_s
        early = max(params.net_serve_s - flown_s, 0.0) / params.serve_early_s
        cost += min(early**2, params.serve_flight_most)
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
