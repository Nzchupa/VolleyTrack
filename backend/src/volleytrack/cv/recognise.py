"""Group the tracks of a team into players by looks, jersey number and place (SPEC §5.6a, D52).

Every pair of tracks gets a score: how alike the two people look, whether the numbers read
on them agree, and whether one could have walked from the end of the first track to the start
of the second. Two tracks seen at the same time are never one player. Groups grow by the best
average score, then single tracks move to a better group while there is one.
DE: Tracks eines Teams nach Aussehen, Rückennummer und Ort zu Spielern gruppieren. Jedes Paar
bekommt eine Punktzahl; gleichzeitig sichtbare Tracks sind nie ein Spieler. Gruppen wachsen
nach der besten mittleren Punktzahl, danach wechseln einzelne Tracks in eine bessere Gruppe.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from volleytrack.cv.appearance import LOOK_DIMS, TrackLook
from volleytrack.cv.geometry import NET_Y_M
from volleytrack.cv.identity import TEAM_CAPACITY, UNKNOWN_TEAM_CAPACITY, Tracklet
from volleytrack.cv.jersey import best_number, contradict

# Similarity (−1…1) from which looks speak for the same person, and their weight.
# DE: Ähnlichkeit, ab der das Aussehen für dieselbe Person spricht, und ihr Gewicht.
SAME_LOOK = 0.12
LOOK_WEIGHT = 8.0
# Looks count fully from this many clear pictures on (DE: volles Gewicht ab so vielen Bildern).
FULL_LOOK = 6.0
# Two numbers agree or contradict each other; full weight from three sure readings on.
# DE: Zwei Nummern stimmen überein oder widersprechen sich; volles Gewicht ab drei Lesungen.
NUMBER_WEIGHT = 12.0
FULL_NUMBER = 3.0
# Place: only for tracks that follow each other within this time.
# DE: Ort: nur für Tracks, die in dieser Zeit aufeinander folgen.
NEAR_GAP_S = 4.0
PLACE_WEIGHT = 2.0
TOO_FAR = 4.0
RUN_MPS = 7.0
RUN_SLACK_M = 2.5
# One track ends and the next begins at once on the same spot: a cut made because the looks
# changed there (``split_tracks``), so the place says nothing.
# DE: Ein Track endet und sofort beginnt am selben Fleck der nächste: ein Schnitt, weil sich
# dort das Aussehen änderte; der Ort sagt dann nichts.
CUT_GAP_S = 0.2
OVERLAP_S = 0.25
# With the same number read on both, more: a cut or a new track can be a little off.
# DE: Mit derselben gelesenen Nummer mehr: ein Schnitt kann etwas daneben liegen.
SAME_NUMBER_OVERLAP_S = 1.0
NEVER = -1e6

# Groups are first formed inside stretches of this many tracks, then joined: the work grows
# with the length of the video, not with its square.
# DE: Gruppen entstehen erst in Abschnitten aus so vielen Tracks und werden dann verbunden.
STRETCH = 150
BLOCK = 256
MAX_ROUNDS = 20

# A group gets a number from this much evidence and this share of all readings on.
# DE: Ab so viel Beleg und diesem Anteil aller Lesungen bekommt eine Gruppe eine Nummer.
NUMBER_EVIDENCE = 3.0
NUMBER_SHARE = 0.7

# Clearly in one half: this far from the net. Looks decide the side only with this many such
# tracks on each side, and when they get this share of them right.
# DE: Klar in einer Hälfte: so weit vom Netz. Das Aussehen entscheidet die Seite nur bei so
# vielen solchen Tracks je Seite und wenn es diesen Anteil davon richtig zuordnet.
CLEAR_OF_NET_M = 2.0
MIN_CLEAR_TRACKS = 5
MIN_CLEAR_LOOKS = 4.0
SIDE_LOOK_ACCURACY = 0.85
# Similarity to a player's mean look from which a track off the court is still that player.
# DE: Ab dieser Ähnlichkeit zum mittleren Aussehen eines Spielers ist es noch dieser Spieler.
KNOWN_LOOK = 0.6


@dataclass
class Person:
    """One track as the grouping sees it (DE: ein Track, wie ihn die Gruppierung sieht)."""

    track_no: int
    t_start: float
    t_end: float
    start_xy: tuple[float, float]
    end_xy: tuple[float, float]
    court_s: float
    look: TrackLook | None = None
    pin: str | None = None


@dataclass
class Group:
    track_nos: list[int]
    number: int | None  # read off the jersey, None when unsure
    evidence: float = field(default=0.0)


def people_of(
    tracklets: list[Tracklet],
    looks: dict[int, TrackLook],
    pins: dict[int, str] | None = None,
) -> list[Person]:
    return [
        Person(
            track_no=t.track_no,
            t_start=t.t_start,
            t_end=t.t_end,
            start_xy=t.start_xy,
            end_xy=t.end_xy,
            court_s=t.court_s,
            look=looks.get(t.track_no),
            pin=(pins or {}).get(t.track_no),
        )
        for t in tracklets
    ]


def slots_by_look(
    tracklets: list[Tracklet],
    looks: dict[int, TrackLook],
    *,
    group_labels: dict[str, str],
    capacity: dict[str, int],
    pins: dict[int, str] | None = None,
) -> tuple[dict[int, str], dict[int, int]]:
    """Slot ("A3") per track as in ``identity.stitch_identities``, and the number read.

    DE: Slot („A3“) je Track wie in ``identity.stitch_identities`` und die gelesene Nummer.
    """
    teams: dict[str, list[Tracklet]] = defaultdict(list)
    for tracklet in tracklets:
        teams[tracklet.group].append(tracklet)
    slots: dict[int, str] = {}
    numbers: dict[int, int] = {}
    for team, members in teams.items():
        limit = capacity.get(team, TEAM_CAPACITY if team else UNKNOWN_TEAM_CAPACITY)
        first_seen = {t.track_no: t.t_start for t in members}
        groups = [g for g in group_players(people_of(members, looks, pins), limit) if g.track_nos]
        groups.sort(key=lambda g: min((first_seen[no], no) for no in g.track_nos))
        for slot, group in enumerate(groups, start=1):
            for no in group.track_nos:
                slots[no] = f"{group_labels.get(team, '?')}{slot}"
                if group.number is not None:
                    numbers[no] = group.number
    return slots, numbers


def group_players(people: list[Person], capacity: int) -> list[Group]:
    """At most ``capacity`` groups, plus one for every further player with a sure number.

    A substitute has a number of their own, so they do not have to share a group with the
    player they replaced. Tracks that fit nowhere get no group (bench, a stray box).
    DE: Höchstens ``capacity`` Gruppen, dazu eine für jeden weiteren Spieler mit sicherer
    Nummer: ein Eingewechselter muss keine Gruppe teilen. Was nirgends passt, bleibt ohne.
    """
    if not people:
        return []
    people = sorted(people, key=lambda p: (p.t_start, p.track_no))
    score = _scores(people)
    label = _grow(score)
    label = _improve(score, label)
    return _fit(people, score, label, capacity)


def _verdicts() -> np.ndarray:
    """(100, 100): +1 same number, −1 two players, 0 no number or half of the other one."""
    out = np.zeros((100, 100), dtype=np.float32)
    for one in range(1, 100):
        for other in range(1, 100):
            out[one, other] = float(one == other) - float(contradict(one, other))
    return out


def _scores(people: list[Person]) -> np.ndarray:
    n = len(people)
    start = np.array([p.t_start for p in people])
    end = np.array([p.t_end for p in people])
    first = np.array([p.start_xy for p in people])
    final = np.array([p.end_xy for p in people])
    looks = [p.look for p in people]
    vectors = np.array([k.look if k else np.zeros(LOOK_DIMS) for k in looks], dtype=np.float32)
    seen = np.array([k.seen if k else 0.0 for k in looks])
    best = [k.best_number() if k else (0, 0.0, 0.0) for k in looks]
    number = np.array([b[0] for b in best])
    evidence = np.minimum([b[1] for b in best], FULL_NUMBER) / FULL_NUMBER
    share = np.array([b[2] for b in best])

    verdict = _verdicts()
    # In blocks: a whole match has thousands of tracks, and full-size steps in between would
    # need many times the memory of the result.
    # DE: In Blöcken: ein ganzes Spiel hat Tausende Tracks; Zwischenschritte in voller Größe
    # bräuchten ein Vielfaches des Speichers.
    score = np.empty((n, n), dtype=np.float32)
    for k in range(0, n, BLOCK):
        b = slice(k, k + BLOCK)
        trust = np.minimum(1.0, np.sqrt(np.minimum(seen[b, None], seen[None]) / FULL_LOOK))
        part = (vectors[b] @ vectors.T - SAME_LOOK) * LOOK_WEIGHT * trust
        agree = verdict[number[b, None], number[None]]
        part += (
            agree
            * NUMBER_WEIGHT
            * np.minimum(evidence[b, None], evidence[None])
            * np.minimum(share[b, None], share[None])
        )
        # Gap and way from the end of the earlier track to the start of the later one.
        # DE: Lücke und Weg vom Ende des früheren Tracks zum Anfang des späteren.
        earlier = np.arange(n)[b, None] < np.arange(n)[None]
        after = np.where(earlier, start[None] - end[b, None], start[b, None] - end[None])
        way = np.where(
            earlier[..., None], first[None] - final[b, None], first[b, None] - final[None]
        )
        distance = np.hypot(way[..., 0], way[..., 1])
        gap = np.maximum(after, 0.0)
        place = np.where(
            distance > RUN_MPS * gap + RUN_SLACK_M,
            -TOO_FAR,
            PLACE_WEIGHT * (1 - gap / NEAR_GAP_S) * (1 - distance / (2.0 + 3.0 * gap)),
        )
        cut = (after > 0) & (after < CUT_GAP_S) & (place > 0)
        part += np.where((gap < NEAR_GAP_S) & ~cut, place, 0.0)
        together = np.minimum(end[b, None], end[None]) - np.maximum(start[b, None], start[None])
        part[together > np.where(agree > 0, SAME_NUMBER_OVERLAP_S, OVERLAP_S)] = NEVER
        score[b] = part
    # Two players clicked on one frame are two people.
    # DE: Zwei auf einem Frame angeklickte Spieler sind zwei Personen.
    pinned = [i for i in range(n) if people[i].pin]
    for i in pinned:
        for j in pinned:
            a, b = str(people[i].pin), str(people[j].pin)
            if a != b and a.split(":", 1)[0] == b.split(":", 1)[0]:
                score[i, j] = NEVER
    np.fill_diagonal(score, 0.0)
    return score


def _join(total: np.ndarray, size: np.ndarray) -> np.ndarray:
    """Greedy joining on summed scores between parts; returns a label per part.

    DE: Gieriges Verbinden anhand summierter Punktzahlen; Label je Teil.
    """
    n = len(total)
    total = total.astype(np.float64)
    size = size.astype(np.float64)
    label = np.arange(n)
    np.fill_diagonal(total, -np.inf)
    while n > 1:
        mean = total / np.sqrt(size[:, None] * size[None])
        i, j = divmod(int(np.argmax(mean)), n)
        if not mean[i, j] > 0:
            break
        total[i] += total[j]
        total[:, i] = total[i]
        total[i, i] = -np.inf
        total[j] = total[:, j] = -np.inf
        size[i] += size[j]
        label[label == j] = i
    return np.unique(label, return_inverse=True)[1].reshape(-1)


def _sums(score: np.ndarray, label: np.ndarray, groups: int) -> np.ndarray:
    """Summed score of every track with every group, (n, groups)."""
    out = np.zeros((len(score), groups))
    for g in range(groups):
        out[:, g] = score[:, label == g].sum(axis=1, dtype=np.float64)
    return out


def _grow(score: np.ndarray) -> np.ndarray:
    n = len(score)
    label = np.empty(n, dtype=np.int64)
    groups = 0
    for k in range(0, n, STRETCH):
        part = slice(k, k + STRETCH)
        local = _join(score[part, part], np.ones(len(score[part])))
        label[part] = local + groups
        groups += int(local.max()) + 1
    if n > STRETCH:
        by_track = _sums(score, label, groups)
        total = np.zeros((groups, groups))
        np.add.at(total, label, by_track)
        label = _join(total, np.bincount(label, minlength=groups))[label]
    return label


def _improve(score: np.ndarray, label: np.ndarray) -> np.ndarray:
    """Move single tracks to the group they fit best (DE: Tracks in die beste Gruppe)."""
    label = label.copy()
    groups = int(label.max()) + 1
    sums = _sums(score, label, groups)
    for _ in range(MAX_ROUNDS):
        moved = False
        for i in range(len(score)):
            best = int(np.argmax(sums[i]))
            if sums[i, best] > sums[i, label[i]] + 1e-3:
                sums[:, label[i]] -= score[:, i]
                sums[:, best] += score[:, i]
                label[i] = best
                moved = True
        if not moved:
            break
    return label


def _number(people: list[Person], members: np.ndarray) -> tuple[int | None, float]:
    votes: dict[int, float] = defaultdict(float)
    for i in members.tolist():
        look = people[i].look
        for number, chance in (look.numbers if look else {}).items():
            votes[number] += chance
    number, evidence, share = best_number(votes)
    if evidence < NUMBER_EVIDENCE or share < NUMBER_SHARE:
        return None, 0.0
    return number, evidence


def _fit(people: list[Person], score: np.ndarray, label: np.ndarray, capacity: int) -> list[Group]:
    court_s = np.array([p.court_s for p in people])
    pinned = np.array([p.pin is not None for p in people])
    found = []
    for g in np.unique(label).tolist():
        members = np.flatnonzero(label == g)
        found.append((members, *_number(people, members)))
    found.sort(key=lambda f: (bool(pinned[f[0]].any()), float(court_s[f[0]].sum())), reverse=True)

    # One number, one player: the group with the most evidence keeps it.
    # DE: Eine Nummer, ein Spieler: die Gruppe mit dem meisten Beleg behält sie.
    owner: dict[int, int] = {}
    for k, (_, number, evidence) in enumerate(found):
        if number is not None and (number not in owner or evidence > found[owner[number]][2]):
            owner[number] = k

    kept: list[int] = []
    rest: list[int] = []
    for k in range(len(found)):
        numbered = found[k][1] is not None and owner[found[k][1]] == k
        (kept if len(kept) < capacity or numbered else rest).append(k)
    label = np.full(len(people), -1)
    for slot, k in enumerate(kept):
        label[found[k][0]] = slot
    sums = _sums(score, label, len(kept))
    for k in rest:
        for i in found[k][0].tolist():
            best = int(np.argmax(sums[i]))
            if sums[i, best] > NEVER / 10:
                label[i] = best
                sums[:, best] += score[:, i]
    return [
        Group(
            [people[i].track_no for i in np.flatnonzero(label == slot).tolist()],
            found[k][1] if found[k][1] is not None and owner[found[k][1]] == k else None,
            found[k][2],
        )
        for slot, k in enumerate(kept)
    ]


def known_players(people: list[Person], edge: list[Person]) -> set[int]:
    """Tracks of ``edge`` (mostly outside the play area) that belong to a player of ``people``.

    A player running off the court, or a piece of a track cut there, fails the play-area
    filter although it is the same person. Bench and spectators look like nobody on the court.
    DE: Tracks aus ``edge`` (meist außerhalb des Spielbereichs), die zu einem Spieler aus
    ``people`` gehören: wer kurz vom Feld läuft, fällt sonst durch den Filter. Bank und
    Zuschauer sehen niemandem auf dem Feld ähnlich.
    """
    edge = [p for p in edge if p.look and p.look.seen >= MIN_CLEAR_LOOKS]
    people = [p for p in people if p.look]
    if not edge or not people:
        return set()
    everyone = sorted(people + edge, key=lambda p: (p.t_start, p.track_no))
    guest = np.isin([p.track_no for p in everyone], [p.track_no for p in edge])
    score = _scores(everyone)
    label = np.full(len(everyone), -1)
    inner = score[np.ix_(~guest, ~guest)]
    label[~guest] = _improve(inner, _grow(inner))
    groups = int(label.max()) + 1
    sums = _sums(score, label, groups)
    means = np.zeros((groups, LOOK_DIMS))
    for person, group in zip(everyone, label.tolist(), strict=True):
        if group >= 0 and person.look:
            means[group] += person.look.look * person.look.seen
    means /= np.maximum(np.linalg.norm(means, axis=1, keepdims=True), 1e-9)
    found: set[int] = set()
    for i in np.flatnonzero(guest).tolist():
        look = everyone[i].look
        assert look is not None
        alike = means @ look.look
        best = int(np.argmax(np.where(sums[i] > 0, alike, -1.0)))
        if sums[i, best] > 0 and alike[best] >= KNOWN_LOOK:
            found.add(everyone[i].track_no)
            sums[:, best] += score[:, i]
    return found


def sides_by_look(
    people: list[Person], near: dict[int, bool], y_m: dict[int, np.ndarray]
) -> dict[int, bool]:
    """Side of the net per track, corrected by looks and numbers.

    At the net a few centimetres of foot-point error put a player on the other side. So all
    tracks are grouped into players first, both teams together, and a player gets one side:
    tracks well inside one half vote by where they are, tracks near the net by which team they
    look like (only if looks tell the clear tracks apart, i.e. the kits differ enough).
    DE: Netzseite je Track, korrigiert durch Aussehen und Nummer. Am Netz kippen wenige
    Zentimeter die Seite. Darum werden erst alle Tracks beider Teams zu Spielern gruppiert, und
    ein Spieler bekommt eine Seite: klare Tracks stimmen nach ihrem Ort, Tracks am Netz danach,
    welchem Team sie ähnlich sehen (nur, wenn die Trikots verschieden genug sind).
    """
    people = sorted((p for p in people if p.look), key=lambda p: (p.t_start, p.track_no))
    if len(people) < 2:
        return near
    side = np.array([1.0 if near[p.track_no] else -1.0 for p in people])
    seen = np.array([min(p.look.seen, 15.0) if p.look else 0.0 for p in people])
    clear = np.array(
        [float(np.mean(np.abs(y_m[p.track_no] - NET_Y_M) >= CLEAR_OF_NET_M)) > 0.6 for p in people]
    )
    team = _team_by_look(people, side, seen, clear & (seen >= MIN_CLEAR_LOOKS))
    score = _scores(people)
    opposite = (side[:, None] != side[None]) & clear[:, None] & clear[None]
    score[opposite] = NEVER
    label = _improve(score, _grow(score))
    vote = np.where(clear, side, 0.5 * team) * seen
    total = np.bincount(label, weights=vote)[label]
    out = dict(near)
    for person, votes in zip(people, total.tolist(), strict=True):
        if votes:
            out[person.track_no] = votes > 0
    return out


def _team_by_look(
    people: list[Person], side: np.ndarray, seen: np.ndarray, clear: np.ndarray
) -> np.ndarray:
    """+1 / −1 = looks like the near / far team, learned from the clear tracks; 0 = no idea.

    DE: +1 / −1 = sieht aus wie das vordere / hintere Team, gelernt an den klaren Tracks.
    """
    unknown = np.zeros(len(people))
    if min((clear & (side > 0)).sum(), (clear & (side < 0)).sum()) < MIN_CLEAR_TRACKS:
        return unknown
    x = np.column_stack([np.array([p.look.look for p in people if p.look]), np.ones(len(people))])

    def fit(rows: np.ndarray) -> np.ndarray:
        weight = seen[rows].astype(float)
        for one in (1.0, -1.0):
            weight[side[rows] == one] /= weight[side[rows] == one].sum() + 1e-9
        ridge = 0.05 * np.eye(x.shape[1])
        return np.linalg.solve(
            x[rows].T @ (x[rows] * weight[:, None]) + ridge, x[rows].T @ (weight * side[rows])
        )

    rows = np.flatnonzero(clear)
    fold = np.arange(len(rows)) % 5
    right = 0.0
    for k in range(5):
        test = rows[fold == k]
        right += seen[test][(x[test] @ fit(rows[fold != k])) * side[test] > 0].sum()
    if right < SIDE_LOOK_ACCURACY * seen[rows].sum():
        return unknown
    return np.sign(x @ fit(rows))
