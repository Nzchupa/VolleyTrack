"""Finding lost points with the real score (SPEC §5.8d), on made-up matches.

DE: Verlorene Punkte mit dem echten Spielstand finden, an erfundenen Spielen.
"""

from __future__ import annotations

import random
from dataclasses import replace

from volleytrack.services.score_check import Item, Missed, check_sets, split_sets


def played(sets: list[tuple[int, int]], seed: int = 1) -> tuple[list[Item], list[int]]:
    """Rallies of whole sets with pauses of 14–22 s, and the first rally of each set."""
    rng = random.Random(seed)
    items: list[Item] = []
    firsts, at = [], 10.0
    for a, b in sets:
        firsts.append(len(items))
        order = [0] * a + [1] * b
        rng.shuffle(order)
        # The winner of the set makes its last point (DE: der Satzsieger macht den letzten Punkt).
        winner = int(b > a)
        order.remove(winner)
        order.append(winner)
        server = 0
        for team in order:
            length = rng.uniform(5, 14)
            items.append(Item(str(len(items)), "v", at, at + length, team, server, confidence=0.95))
            at += length + rng.uniform(14, 22)
            server = team
        at += 150
    return items, firsts


def check(items, real, missed=(), length_s=10_000.0):
    return check_sets(items, real, list(missed), {"v": length_s})


def test_nothing_to_say_when_the_score_agrees() -> None:
    items, _ = played([(25, 21), (22, 25)])
    for result in check(items, [(25, 21), (22, 25)]):
        assert (result.missing, result.surplus, result.places) == ((0, 0), (0, 0), [])


def test_sets_are_told_apart_although_points_are_missing() -> None:
    real = [(25, 21), (22, 25), (25, 17)]
    items, firsts = played(real)
    lost = {5, 12, 30, firsts[1] + 3, firsts[1] + 20}
    kept = [i for k, i in enumerate(items) if k not in lost]
    starts = [next(k for k, i in enumerate(kept) if int(i.id) >= f) for f in firsts]
    assert [first for first, _ in split_sets(kept, real)] == starts
    # Only the first set entered: the rest is left alone (DE: nur Satz 1 eingegeben).
    assert split_sets(kept, real[:1]) == [(0, starts[1])]


def test_a_border_set_by_the_owner_stays() -> None:
    items, _ = played([(25, 21), (22, 25)])
    items[40] = replace(items[40], starts_set=True)
    assert [first for first, _ in split_sets(items, [(25, 21), (22, 25)])] == [0, 40]


def test_lost_rallies_come_first() -> None:
    hits = places = 0
    for seed in range(20):
        items, _ = played([(25, 21)], seed)
        lost = sorted(random.Random(seed).sample(range(2, 44), 4))
        kept = [i for k, i in enumerate(items) if k not in lost]
        [result] = check(kept, [(25, 21)])
        assert sum(result.missing) == 4
        asked = result.places[: 2 * 4]
        for k in lost:
            at = items[k].start_s
            hits += any(p.start_s <= at <= p.end_s for p in asked)
            places += 1
    # Every hole in the drawn rhythm is found; a real match is not that regular.
    # DE: Im gezeichneten Rhythmus fällt jede Lücke auf; ein echtes Spiel ist nicht so regelmäßig.
    assert hits == places


def test_the_next_server_names_the_team_of_the_lost_point() -> None:
    items, _ = played([(25, 21)])
    k = next(k for k in range(1, 44) if items[k].winner == 1 and items[k - 1].winner == 0)
    kept = items[:k] + items[k + 1 :]
    [result] = check(kept, [(25, 21)])
    place = result.places[0]
    assert (place.kind, place.index, place.team) == ("missed", k, 1)
    assert "server" in place.reasons
    # A serve seen in the pause makes it surer still, and gives the moment.
    gone = Missed("v", items[k].start_s, items[k].end_s, items[k].server)
    [result] = check(kept, [(25, 21)], [gone])
    assert result.places[0].found == gone
    assert result.places[0].chance > place.chance


def test_a_rally_without_winner_is_asked_first() -> None:
    items, _ = played([(25, 21)])
    items[10] = replace(items[10], winner=None)
    [result] = check(items, [(25, 21)])
    assert (result.places[0].kind, result.places[0].index) == ("no_winner", 10)
    assert result.places[0].team == items[11].server
    # Nobody's point by the owner's word is no lost one (DE: „niemand gewann“ ist kein Verlust).
    items[10] = replace(items[10], manual=True)
    [result] = check(items, [(25, 21)])
    assert all(p.kind != "no_winner" for p in result.places)


def test_the_loser_never_makes_the_last_point() -> None:
    items, _ = played([(25, 23)])
    end = max(k for k in range(48) if items[k].winner == 1) + 1
    [result] = check(items[:end], [(25, 23)])
    assert result.places[0].reasons == ["last_point"]
    assert result.places[0].team == 0


def test_a_point_given_to_the_wrong_team() -> None:
    items, _ = played([(25, 21)])
    k = next(k for k in range(5, 40) if items[k].winner == 0)
    items[k] = replace(items[k], winner=1, confidence=0.4, conflict=True)
    [result] = check(items, [(25, 21)])
    assert (result.missing, result.surplus) == ((1, 0), (0, 1))
    assert (result.places[0].kind, result.places[0].index) == ("winner", k)
    # Also when it was a slip of the hand (DE: auch bei einem Vertipper).
    items[k] = replace(items[k], manual=True, conflict=False)
    [result] = check(items, [(25, 21)])
    assert ("winner", k) in [(p.kind, p.index) for p in result.places]


def test_a_rally_too_many() -> None:
    items, _ = played([(25, 21)])
    before = items[7]
    ghost = Item(
        "ghost", "v", before.end_s + 3, before.end_s + 6, 0, None, False, 0.5, False, False
    )
    [result] = check([*items[:8], ghost, *items[8:]], [(25, 21)])
    assert (result.places[0].kind, result.places[0].index) == ("extra", 8)


def test_a_set_that_was_not_filmed() -> None:
    """The first set is entered as 0 : 0 (DE: der erste Satz wird als 0 : 0 eingegeben)."""
    items, _ = played([(21, 25)])
    first, second = check(items, [(0, 0), (21, 25)])
    assert (first.first, first.end, first.places) == (0, 0, [])
    assert (second.missing, second.surplus) == ((0, 0), (0, 0))
