"""Stitch raw tracklets into stable player identities ("slots") per team (SPEC §5.6a).

ByteTrack starts a new track number whenever it loses a player for longer than its buffer
(occlusion at the net, a missed far player, a player leaving the frame). This offline pass
links such tracklets into a small, fixed set of identities per team — 6 on court plus the
libero — using only time, court position (metres) and the team from jersey colour:

1. Short gaps: a min-cost bipartite matching (Hungarian) links the end of one tracklet to
   the start of another of the same team when the player could physically walk that far
   in the gap. Unlinked pairs cost ``NEW_IDENTITY_COST``, so a link is only made when it is
   cheaper than starting a new identity.
2. Capacity: while a team still has more identities than ``capacity``, the two identities
   with the cheapest junction that never overlap in time are merged. This is what turns
   a substitute or a long absence into the same slot; the owner corrects it in the track
   editor (a substitution is a number change inside a slot).

Raw tracks are never modified; the result is a derived ``track_no → label`` map.
DE: Roh-Tracklets offline zu stabilen Spieler-Identitäten („Slots“) je Team verbinden:
kurze Lücken per Ungarischer Methode (Zeit + Position in Metern + Team), danach Identitäten
ohne zeitliche Überlappung zusammenführen, bis die Kapazität (6 + Libero) erreicht ist.
Rohdaten bleiben unverändert; Ergebnis ist eine abgeleitete Zuordnung.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment

from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M
from volleytrack.cv.rows import Rows

# A volleyball player rarely exceeds this; plus slack for foot-point jitter.
# DE: Schneller läuft ein Volleyballer kaum; plus Reserve für Fußpunkt-Rauschen.
MAX_SPEED_MPS = 6.0
POSITION_SLACK_M = 1.5
# Gaps up to this long are linked in the matching step (step 1).
# DE: Lücken bis zu dieser Länge werden im Matching-Schritt verbunden.
MAX_LINK_GAP_S = 8.0
# Cost weights: metres of jump + seconds of gap, compared with starting a new identity.
# DE: Kostengewichte: Sprung in Metern + Lücke in Sekunden, verglichen mit neuer Identität.
GAP_COST_PER_S = 0.5
NEW_IDENTITY_COST = 6.0
# Tolerated overlap when two tracklets of one player briefly coexist (duplicate boxes).
# DE: Tolerierte Überlappung, wenn zwei Tracklets eines Spielers kurz parallel existieren.
OVERLAP_TOLERANCE_S = 0.2
# 6 on court + libero.
# DE: 6 auf dem Feld + Libero.
TEAM_CAPACITY = 7
UNKNOWN_TEAM_CAPACITY = 14
# Positions at the ends of a tracklet are the median of this many samples (less jitter).
# DE: Positionen an den Tracklet-Enden = Median dieser Anzahl Samples (weniger Rauschen).
END_SAMPLES = 5
# End velocity is fitted over this window and extrapolated at most this far.
# DE: Endgeschwindigkeit über dieses Fenster geschätzt und höchstens so weit extrapoliert.
VELOCITY_WINDOW_S = 0.5
MAX_EXTRAPOLATE_S = 1.0
COURT_MARGIN_M = 0.5


@dataclass
class Tracklet:
    track_no: int
    group: str  # team id, or "" when the team is unknown
    t_start: float
    t_end: float
    start_xy: tuple[float, float]
    end_xy: tuple[float, float]
    # Velocity (m/s) at both ends, for extrapolating across a gap.
    # DE: Geschwindigkeit (m/s) an beiden Enden, um über eine Lücke zu extrapolieren.
    start_v: tuple[float, float] = (0.0, 0.0)
    end_v: tuple[float, float] = (0.0, 0.0)
    # Seconds with the foot point on the court itself (± 0.5 m), to rank overflow slots.
    # DE: Sekunden mit Fußpunkt auf dem Feld selbst (± 0,5 m), um überzählige Slots zu ordnen.
    court_s: float = 0.0
    # Anchor ("frame:key") when the owner clicked this player on an anchor frame.
    # DE: Anker ("Frame:Schlüssel"), wenn der Besitzer diesen Spieler angeklickt hat.
    pin: str | None = None


@dataclass
class _Identity:
    group: str
    members: list[Tracklet] = field(default_factory=list)

    def pins(self) -> set[str]:
        return {m.pin for m in self.members if m.pin}

    def intervals(self) -> list[tuple[float, float]]:
        return sorted((m.t_start, m.t_end) for m in self.members)

    @property
    def t_first(self) -> float:
        return min(m.t_start for m in self.members)


def make_tracklets(
    rows_by_track: dict[int, Rows | list[dict]],
    xy_by_track: dict[int, tuple[np.ndarray, np.ndarray]],
    groups: dict[int, str | None],
) -> list[Tracklet]:
    """Build tracklets from raw rows (sorted by frame) and their court positions.

    DE: Tracklets aus Rohzeilen (nach Frame sortiert) und ihren Feldpositionen bauen.
    """
    tracklets: list[Tracklet] = []
    for track_no, rows in rows_by_track.items():
        if not len(rows):
            continue
        xs, ys = xy_by_track[track_no]
        ts = Rows.of(rows).column("t_s")
        k = min(END_SAMPLES, len(rows))
        on_court = (
            (xs >= -COURT_MARGIN_M)
            & (xs <= COURT_WIDTH_M + COURT_MARGIN_M)
            & (ys >= -COURT_MARGIN_M)
            & (ys <= COURT_LENGTH_M + COURT_MARGIN_M)
        )
        tracklets.append(
            Tracklet(
                track_no=track_no,
                group=groups.get(track_no) or "",
                t_start=float(ts[0]),
                t_end=float(ts[-1]),
                start_xy=(float(np.median(xs[:k])), float(np.median(ys[:k]))),
                end_xy=(float(np.median(xs[-k:])), float(np.median(ys[-k:]))),
                start_v=_fit_velocity(ts, xs, ys, at_end=False),
                end_v=_fit_velocity(ts, xs, ys, at_end=True),
                court_s=float(on_court.mean()) * float(ts[-1] - ts[0]),
            )
        )
    return tracklets


def _fit_velocity(
    ts: np.ndarray, xs: np.ndarray, ys: np.ndarray, *, at_end: bool
) -> tuple[float, float]:
    """Least-squares velocity over the first/last ``VELOCITY_WINDOW_S`` of a tracklet.

    DE: Geschwindigkeit per kleinster Quadrate über das erste/letzte Zeitfenster.
    """
    if len(ts) < 3:
        return (0.0, 0.0)
    mask = ts >= ts[-1] - VELOCITY_WINDOW_S if at_end else ts <= ts[0] + VELOCITY_WINDOW_S
    if mask.sum() < 3 or np.ptp(ts[mask]) <= 0:
        return (0.0, 0.0)
    vx = float(np.polyfit(ts[mask], xs[mask], 1)[0])
    vy = float(np.polyfit(ts[mask], ys[mask], 1)[0])
    speed = float(np.hypot(vx, vy))
    if speed > MAX_SPEED_MPS:  # projection noise, not motion
        return (vx * MAX_SPEED_MPS / speed, vy * MAX_SPEED_MPS / speed)
    return (vx, vy)


def _link_cost(a: Tracklet, b: Tracklet, max_gap_s: float) -> float | None:
    """Cost of ``b`` continuing ``a``, or None when physically impossible.

    DE: Kosten, dass ``b`` ``a`` fortsetzt, oder None, wenn physikalisch unmöglich.
    """
    if a.group != b.group:
        return None
    if a.pin and b.pin and a.pin != b.pin and a.pin.split(":", 1)[0] == b.pin.split(":", 1)[0]:
        return None  # two players clicked on the same frame
    gap = b.t_start - a.t_end
    if gap < -OVERLAP_TOLERANCE_S or gap > max_gap_s:
        return None
    gap = max(gap, 0.0)
    dist = float(np.hypot(b.start_xy[0] - a.end_xy[0], b.start_xy[1] - a.end_xy[1]))
    if dist > MAX_SPEED_MPS * gap + POSITION_SLACK_M:
        return None
    # Meet in the middle: extrapolate a forward and b backward by half the gap, so two
    # players lost side by side are told apart by where they were heading.
    # DE: In der Mitte treffen: a vorwärts und b rückwärts um die halbe Lücke
    # extrapolieren, damit nebeneinander verlorene Spieler an der Richtung unterscheidbar sind.
    half = min(gap / 2.0, MAX_EXTRAPOLATE_S)
    ax = a.end_xy[0] + a.end_v[0] * half
    ay = a.end_xy[1] + a.end_v[1] * half
    bx = b.start_xy[0] - b.start_v[0] * half
    by = b.start_xy[1] - b.start_v[1] * half
    return float(np.hypot(bx - ax, by - ay)) + GAP_COST_PER_S * gap


def _link_short_gaps(tracklets: list[Tracklet]) -> list[_Identity]:
    """Step 1: Hungarian matching of tracklet ends to tracklet starts.

    DE: Schritt 1: Ungarische Zuordnung von Tracklet-Enden zu Tracklet-Anfängen.
    """
    n = len(tracklets)
    if n == 0:
        return []
    big = 1e9
    # Augmented matrix: [links | "end here"] over [links ; "start here"], the standard
    # trick to let every tracklet stay unlinked at a fixed price.
    # DE: Erweiterte Matrix, damit jedes Tracklet zu festem Preis unverbunden bleiben kann.
    cost = np.full((2 * n, 2 * n), big)
    # Only starts shortly after the end can continue a tracklet; a long match has thousands.
    # DE: Nur Anfänge kurz nach dem Ende kommen in Frage; ein langes Spiel hat Tausende.
    starts = np.array([t.t_start for t in tracklets])
    by_start = np.argsort(starts, kind="stable")
    for i, a in enumerate(tracklets):
        window = (a.t_end - OVERLAP_TOLERANCE_S, a.t_end + MAX_LINK_GAP_S)
        lo = np.searchsorted(starts, window[0], side="left", sorter=by_start)
        hi = np.searchsorted(starts, window[1], side="right", sorter=by_start)
        for j in by_start[lo:hi].tolist():
            b = tracklets[j]
            if i == j:
                continue
            c = _link_cost(a, b, MAX_LINK_GAP_S)
            if c is not None:
                cost[i, j] = c
        cost[i, n + i] = NEW_IDENTITY_COST / 2
        cost[n + i, i] = NEW_IDENTITY_COST / 2
    cost[n:, n:] = 0.0
    rows, cols = linear_sum_assignment(cost)

    next_of: dict[int, int] = {}
    has_prev: set[int] = set()
    for i, j in zip(rows, cols, strict=True):
        if i < n and j < n and cost[i, j] < big:
            next_of[i] = j
            has_prev.add(j)

    identities: list[_Identity] = []
    for start in range(n):
        if start in has_prev:
            continue
        identity = _Identity(group=tracklets[start].group)
        cur: int | None = start
        while cur is not None:
            identity.members.append(tracklets[cur])
            cur = next_of.get(cur)
        identities.append(identity)
    return identities


def _overlaps(a: _Identity, b: _Identity) -> bool:
    """True when the two identities are on screen at the same time (beyond the tolerance).

    DE: True, wenn beide Identitäten gleichzeitig sichtbar sind (über die Toleranz hinaus).
    """
    ia, ib = a.intervals(), b.intervals()
    i = j = 0
    while i < len(ia) and j < len(ib):
        (s1, e1), (s2, e2) = ia[i], ib[j]
        if min(e1, e2) - max(s1, s2) > OVERLAP_TOLERANCE_S:
            return True
        if e1 < e2:
            i += 1
        else:
            j += 1
    return False


def _junction_cost(a: _Identity, b: _Identity) -> float:
    """Mean jump in metres where the merged identity switches between ``a`` and ``b``.

    DE: Mittlerer Sprung in Metern an den Stellen, wo die Identität zwischen a und b wechselt.
    """
    merged = sorted(
        [(m, 0) for m in a.members] + [(m, 1) for m in b.members], key=lambda x: x[0].t_start
    )
    jumps = [
        float(np.hypot(nxt.start_xy[0] - prev.end_xy[0], nxt.start_xy[1] - prev.end_xy[1]))
        for (prev, src_prev), (nxt, src_next) in zip(merged, merged[1:], strict=False)
        if src_prev != src_next
    ]
    return float(np.mean(jumps)) if jumps else 0.0


def _pins_conflict(a: _Identity, b: _Identity) -> bool:
    """True when ``a`` and ``b`` hold two different clicks of the same anchor frame.

    Two players clicked on one frame are two people, however well their tracks would fit.
    Clicks on different frames (set 1 and set 2) may well be the same player.
    DE: True, wenn a und b zwei verschiedene Klicks desselben Anker-Frames tragen: zwei
    auf einem Frame angeklickte Spieler sind zwei Personen.
    """
    frames_a: dict[str, set[str]] = defaultdict(set)
    for pin in a.pins():
        frames_a[pin.split(":", 1)[0]].add(pin)
    for pin in b.pins():
        same_frame = frames_a.get(pin.split(":", 1)[0])
        if same_frame and pin not in same_frame:
            return True
    return False


def _pair_cost(a: _Identity, b: _Identity) -> float:
    if _overlaps(a, b) or _pins_conflict(a, b):
        return np.inf
    return _junction_cost(a, b)


def _merge_to_capacity(identities: list[_Identity], capacity: int) -> list[_Identity]:
    """Step 2: merge non-overlapping identities until at most ``capacity`` remain.

    Pair costs are kept in a matrix and only the merged row is recomputed, so long
    videos with hundreds of fragments stay fast.
    DE: Schritt 2: nicht überlappende Identitäten zusammenführen, bis höchstens
    ``capacity`` übrig sind. Paarkosten in einer Matrix, nur die neue Zeile wird neu berechnet.
    """
    items: list[_Identity | None] = list(identities)
    alive = len(items)
    if alive <= capacity:
        return identities
    n = len(items)
    cost = np.full((n, n), np.inf)
    for i in range(n):
        for j in range(i + 1, n):
            cost[i, j] = cost[j, i] = _pair_cost(items[i], items[j])  # type: ignore[arg-type]

    while alive > capacity:
        flat = int(np.argmin(cost))
        i, j = divmod(flat, n)
        if not np.isfinite(cost[i, j]):
            break  # more people on court at once than capacity (e.g. bench, false boxes)
        keep, gone = items[i], items[j]
        assert keep is not None and gone is not None
        keep.members.extend(gone.members)
        items[j] = None
        alive -= 1
        cost[j, :] = np.inf
        cost[:, j] = np.inf
        for k in range(n):
            other = items[k]
            if k != i and other is not None:
                cost[i, k] = cost[k, i] = _pair_cost(keep, other)
    return [item for item in items if item is not None]


def _court_s(identities: Iterable[_Identity]) -> float:
    return sum(m.court_s for identity in identities for m in identity.members)


def _fill_slots(identities: list[_Identity], capacity: int) -> list[_Identity]:
    """Put linked identities into ``capacity`` slots in the order they appear.

    Merging the cheapest pair first can run into a dead end: the slots become so full of
    holes that nobody else fits, although never more than ``capacity`` people were seen at
    once. In order of appearance a free slot always exists as long as that holds. Where
    more people are seen at once, the ones least on the court wait; they are put in at the
    end if a slot has room for them after all.
    DE: Verbundene Identitäten in der Reihenfolge ihres Auftretens auf ``capacity`` Slots
    verteilen. Zuerst die billigsten Paare zu verbinden endet manchmal in einer Sackgasse,
    obwohl nie zu viele gleichzeitig zu sehen waren. In zeitlicher Reihenfolge ist immer
    ein Slot frei. Sind es doch zu viele, warten die mit der wenigsten Zeit auf dem Feld.
    """

    def priority(identity: _Identity) -> tuple[bool, float]:
        return bool(identity.pins()), _court_s([identity])

    waiting: list[_Identity] = []
    present: list[tuple[float, _Identity]] = []
    for identity in sorted(identities, key=lambda i: i.t_first):
        start = identity.t_first + OVERLAP_TOLERANCE_S
        present = [(end, other) for end, other in present if end > start]
        present.append((max(m.t_end for m in identity.members), identity))
        if len(present) > capacity:
            least = min(present, key=lambda entry: priority(entry[1]))
            present.remove(least)
            waiting.append(least[1])

    slots: list[_Identity] = []
    late = {id(identity) for identity in waiting}
    first = sorted((i for i in identities if id(i) not in late), key=lambda i: i.t_first)
    for identity in first + sorted(waiting, key=priority, reverse=True):
        costs = [_pair_cost(slot, identity) for slot in slots]
        best = int(np.argmin(costs)) if costs else -1
        if len(slots) < capacity and (best < 0 or costs[best] > NEW_IDENTITY_COST):
            slots.append(_copy(identity))
        elif best >= 0 and np.isfinite(costs[best]):
            slots[best].members.extend(identity.members)
    return slots


def _to_slots(identities: list[_Identity], capacity: int) -> list[_Identity]:
    """At most ``capacity`` identities, covering as much time on court as possible.

    DE: Höchstens ``capacity`` Identitäten mit möglichst viel abgedeckter Feldzeit.
    """
    merged = _merge_to_capacity([_copy(i) for i in identities], capacity)
    if len(merged) <= capacity:
        return merged
    kept = _keep_most_on_court(merged, capacity)
    filled = _fill_slots(identities, capacity)
    all_pins = {pin for identity in identities for pin in identity.pins()}

    def quality(slots: list[_Identity]) -> tuple[int, float]:
        # Clicked players first (DE: angeklickte Spieler zuerst).
        return len(all_pins & {p for slot in slots for p in slot.pins()}), _court_s(slots)

    return max(kept, filled, key=quality)


def _copy(identity: _Identity) -> _Identity:
    return _Identity(group=identity.group, members=list(identity.members))


def _keep_most_on_court(identities: list[_Identity], capacity: int) -> list[_Identity]:
    """Keep the ``capacity`` identities that spent the most time on the court.

    More identities than capacity remain only when they overlap in time, i.e. more people
    of one team are seen at once than can play (bench, coach, a stray box). Those extra
    ones get no slot: the overlay then treats them as non-players.
    DE: Die ``capacity`` Identitäten mit der meisten Zeit auf dem Feld behalten. Mehr
    bleiben nur, wenn sie sich zeitlich überlappen (Bank, Trainer, Fehlbox); diese
    bekommen keinen Slot und gelten im Overlay nicht als Spieler.
    """
    if len(identities) <= capacity:
        return identities
    # Clicked players always keep their slot.
    # DE: Angeklickte Spieler behalten immer ihren Slot.
    ranked = sorted(
        identities,
        key=lambda i: (bool(i.pins()), sum(m.court_s for m in i.members)),
        reverse=True,
    )
    return ranked[:capacity]


def stitch_identities(
    tracklets: list[Tracklet],
    *,
    group_labels: dict[str, str],
    capacity: dict[str, int] | None = None,
    pins: dict[int, str] | None = None,
) -> dict[int, str]:
    """Return ``track_no → identity label`` such as ``"A3"`` (team prefix + slot number).

    ``group_labels`` maps a team id to its prefix ("A", "B"); unknown teams use "?".
    Slots are numbered by first appearance within each team. ``pins`` maps a track to
    the anchor click ("frame:key") it was matched to: pinned tracks of one anchor frame
    never share a slot and are never dropped as overflow.
    DE: ``track_no → Label`` wie ``"A3"`` (Team-Präfix + Slot-Nummer) liefern. ``pins``:
    Track → Anker-Klick; angeklickte Tracks eines Frames teilen nie einen Slot.
    """
    caps = capacity or {}
    pin_map = pins or {}
    by_group: dict[str, list[Tracklet]] = defaultdict(list)
    for tracklet in tracklets:
        tracklet.pin = pin_map.get(tracklet.track_no)
        by_group[tracklet.group].append(tracklet)

    result: dict[int, str] = {}
    for group, members in by_group.items():
        default_cap = TEAM_CAPACITY if group else UNKNOWN_TEAM_CAPACITY
        cap = caps.get(group, default_cap)
        identities = _to_slots(_link_short_gaps(members), cap)
        identities.sort(key=lambda identity: identity.t_first)
        prefix = group_labels.get(group, "?")
        for slot, identity in enumerate(identities, start=1):
            for member in identity.members:
                result[member.track_no] = f"{prefix}{slot}"
    return result
