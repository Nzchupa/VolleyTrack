"""Attack map and reception quality from the actions of a rally (SPEC §5.9d).

DE: Angriffskarte und Annahmequalität aus den Aktionen eines Ballwechsels.
"""

from __future__ import annotations

import pytest

from volleytrack.services.actions import Action
from volleytrack.services.shots import rally_shots

FPS = 25.0


def _act(kind, team, t_s, place=None, side=None) -> Action:
    side = (0 if team == "a" else 1) if side is None else side
    x_m, y_m = place or (None, None)
    return Action(
        id=f"{kind}{t_s}", video_id="v", frame_idx=round(t_s * FPS), kind=kind, team_id=team,
        number=7, x_m=x_m, y_m=y_m, side=side if place else None,
    )  # fmt: skip


def _down(result, x_m, y_m) -> dict:
    return {"result": result, "x_m": x_m, "y_m": y_m, "seen": True, "side": int(y_m >= 9)}


def _rally() -> list[Action]:
    return [
        _act("serve", "b", 0.0, (3.0, 15.5)),
        _act("reception", "a", 1.2, (4.0, 3.0)),
        _act("set", "a", 2.4, (6.5, 8.5)),
        _act("attack", "a", 3.8, (1.0, 8.6)),
    ]


def test_a_rally_seen_from_the_side_of_the_team() -> None:
    shots, receptions = rally_shots(_rally(), "a", _down("in", 8.0, 16.0), FPS)
    serve, attack = shots
    # The far team serves "upwards" too, and from behind its end line.
    # DE: Auch das ferne Team schlägt „nach oben“ auf, und zwar von hinter der Grundlinie.
    assert serve["from"] == {"x_m": 6.0, "y_m": 0.0}
    assert serve["to"] == {"x_m": 5.0, "y_m": 15.0}
    assert (serve["result"], serve["zone"]) == ("played", 6)
    assert attack["from"] == {"x_m": 1.0, "y_m": 8.6}
    assert attack["to"] == {"x_m": 8.0, "y_m": 16.0}
    # Zone 5 of the other team lies on the right of the attacker (DE: Zone 5 liegt rechts).
    assert (attack["result"], attack["zone"]) == ("point", 5)
    (reception,) = receptions
    assert (reception["quality"], reception["to"]) == (3, {"x_m": 6.5, "y_m": 8.5})


@pytest.mark.parametrize(
    ("ending", "winner", "result", "zone"),
    [
        (_down("out", 4.0, 19.5), "b", "error", None),
        (_down("net", 4.0, 7.5), "b", "error", None),
        # Down in the other half, yet lost: a later touch was missed, so nobody is blamed.
        # DE: Drüben aufgekommen und doch verloren: eine Berührung fehlt, also kein Fehler.
        (_down("in", 4.0, 14.0), "b", "played", 6),
        (_down("in", 4.0, 14.0), None, "played", 6),
        (None, "b", "played", None),
    ],
)
def test_how_the_last_attack_ended(ending, winner, result, zone) -> None:
    attack = rally_shots(_rally(), winner, ending, FPS)[0][-1]
    assert (attack["result"], attack["zone"]) == (result, zone)


def test_block_and_error_after_an_attack() -> None:
    block = _act("block", "b", 3.9, (1.1, 8.9))
    blocked = rally_shots([*_rally(), block], "b", _down("in", 2.0, 7.0), FPS)[0][-1]
    assert (blocked["result"], blocked["to"], blocked["zone"]) == (
        "blocked",
        {"x_m": 1.1, "y_m": 9.2},
        None,
    )
    off_the_block = rally_shots([*_rally(), block], "a", _down("block_out", -2, 7), FPS)[0][-1]
    assert (off_the_block["result"], off_the_block["to"]) == ("point", {"x_m": -2.0, "y_m": 7.0})
    error = _act("error", "a", 4.5)
    wrong = rally_shots([*_rally(), error], "b", _down("out", 4, 20), FPS)[0][-1]
    assert (wrong["result"], wrong["to"]) == ("error", {"x_m": 4.0, "y_m": 20.0})


@pytest.mark.parametrize(
    ("after", "quality"),
    [
        (_act("set", "a", 2.4, (4.0, 5.6)), 2),
        (_act("set", "a", 2.4, (1.0, 4.0)), 1),
        (_act("tip", "a", 2.4, (6.0, 8.5)), 3),  # the setter plays it over at once
        (_act("attack", "b", 2.4, (4.0, 9.5)), 1),  # flew straight over the net
        (_act("dig", "b", 2.4, (4.0, 7.0)), None),  # wrong team or wrong place
        (_act("set", "a", 1.3, (6.0, 8.0)), None),  # still the same touch
        (_act("set", "a", 8.0, (6.0, 8.0)), None),  # something was missed in between
        (_act("set", "a", 2.4), None),  # tagged by hand where nothing was found
        (_act("error", "a", 1.5), 0),
    ],
)
def test_quality_of_a_reception(after, quality) -> None:
    assert rally_shots([*_rally()[:2], after], None, None, FPS)[1][0]["quality"] == quality


def test_a_reception_that_ends_the_rally_is_lost_only_when_the_end_was_seen() -> None:
    first_two = _rally()[:2]
    lost = _down("touch_out", -3.0, 2.0)
    assert rally_shots(first_two, "b", lost, FPS)[1][0]["quality"] == 0
    assert rally_shots(first_two, "b", None, FPS)[1][0]["quality"] is None
    assert rally_shots(first_two, "a", lost, FPS)[1][0]["quality"] is None


def test_a_tag_without_a_place_still_counts() -> None:
    shots, _ = rally_shots([_act("ace", "a", 0.0)], "a", None, FPS)
    assert (shots[0]["result"], shots[0]["from"], shots[0]["to"]) == ("point", None, None)


def _built(*actions) -> list[tuple]:
    shots, _ = rally_shots(actions, None, None, FPS)
    return [
        (s["phase"], s["pass_quality"], s["setter"])
        for s in shots
        if s["kind"] in ("attack", "tip")
    ]


def _by(number: int, action: Action) -> Action:
    action.number = number
    return action


def test_how_an_attack_came_about() -> None:
    setter = _by(1, _act("set", "a", 2.4, (6.5, 8.5)))
    first = [*_rally()[:2], setter, _rally()[3]]
    assert _built(*first) == [("reception", 3, {"number": 1})]
    # Blocked, dug and hit again: a counter-attack, and without a set there is no pair.
    # DE: Geblockt, abgewehrt, noch einmal: ein Gegenangriff; ohne Zuspiel kein Paar.
    again = [_act("block", "b", 3.9), _act("dig", "a", 4.4), _act("attack", "a", 5.6)]
    assert _built(*first, *again)[1] == ("counter", None, None)
    # The block was not seen: still another attack (DE: der Block fehlt, doch ein neuer Angriff).
    assert _built(*first, *again[1:])[1] == ("counter", None, None)


@pytest.mark.parametrize(
    ("actions", "phase"),
    [
        # The reception was missed, the serve before it was not.
        # DE: Die Annahme fehlt, der Aufschlag davor nicht.
        ([_act("serve", "b", 0), _act("set", "a", 2), _act("attack", "a", 3)], "reception"),
        ([_act("serve", "a", 0), _act("dig", "a", 3), _act("attack", "a", 5)], "counter"),
        ([_act("set", "a", 2), _act("attack", "a", 3)], None),
        ([_act("attack", "a", 3)], None),
    ],
)
def test_phase_when_touches_were_missed(actions, phase) -> None:
    assert _built(*actions)[0][0] == phase


def test_a_second_attack_is_a_counter_attack_when_the_touches_between_were_missed() -> None:
    serve, first, again = _act("serve", "b", 0), _act("attack", "a", 3), _act("attack", "a", 7)
    assert [phase for phase, *_ in _built(serve, first, again)] == ["reception", "counter"]
    assert [phase for phase, *_ in _built(first, again)] == [None, "counter"]


def test_a_pair_needs_two_players() -> None:
    serve = _act("serve", "b", 0)
    same = [serve, _by(7, _act("set", "a", 2)), _by(7, _act("attack", "a", 3))]
    assert _built(*same)[0][2] is None
    unknown = [serve, _by(None, _act("set", "a", 2)), _by(7, _act("attack", "a", 3))]
    assert _built(*unknown)[0][2] == {"number": None}
    late = [serve, _by(1, _act("set", "a", 2)), _by(7, _act("attack", "a", 7))]
    assert _built(*late)[0][2] is None
