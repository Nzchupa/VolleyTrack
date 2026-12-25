"""Balls that fell on a team's half and balls it held (SPEC §5.9j).

DE: Bälle, die auf der Hälfte eines Teams aufkamen, und Bälle, die es hielt.
"""

from __future__ import annotations

import pytest

from volleytrack.services.actions import Action
from volleytrack.services.defence import rally_fall, rally_held

FPS = 25.0
TEAMS = ("a", "b")


def _act(kind, team, t_s, place=None) -> Action:
    side = 0 if team == "a" else 1
    x_m, y_m = place or (4.0, 4.0 if team == "a" else 14.0)
    return Action(
        id=f"{kind}{t_s}", video_id="v", frame_idx=round(t_s * FPS), kind=kind, team_id=team,
        number=7, x_m=x_m, y_m=y_m, side=side,
    )  # fmt: skip


def _down(x_m, y_m, result="in") -> dict:
    side = int(y_m >= 9)
    return {"frame": 100, "result": result, "x_m": x_m, "y_m": y_m, "seen": True, "side": side}


SERVE = _act("serve", "b", 0.0)
RECEPTION = _act("reception", "a", 1.2)
SET = _act("set", "a", 2.4)
ATTACK = _act("attack", "a", 3.8)


def test_a_ball_nobody_touched_seen_from_the_team_that_let_it_fall() -> None:
    fall = rally_fall([SERVE, RECEPTION, SET, ATTACK], TEAMS, "a", _down(8.0, 16.0))
    assert fall is not None
    assert (fall["team_id"], fall["how"], fall["at"]) == ("b", "untouched", (1.0, 2.0))
    assert fall["hit"] == {"kind": "attack", "team_id": "a", "number": 7}


def test_an_ace_names_the_team_that_never_touched_the_ball() -> None:
    fall = rally_fall([SERVE], TEAMS, "b", _down(2.0, 1.0))
    assert fall is not None
    assert (fall["team_id"], fall["how"], fall["hit"]["kind"]) == ("a", "untouched", "serve")


@pytest.mark.parametrize(
    ("last", "how"),
    [
        (_act("dig", "b", 4.5), "touched"),
        (_act("set", "b", 4.5), "touched"),
        (_act("block", "b", 3.9), "block"),
        (_act("error", "b", 4.5), "touched"),
        # Its own attack came down on its own half: no hole in the defence.
        # DE: Der eigene Angriff fiel auf die eigene Hälfte: keine Lücke in der Abwehr.
        (_act("attack", "b", 6.0), None),
        (_act("over", "b", 6.0), None),
    ],
)
def test_how_the_ball_was_lost(last, how) -> None:
    fall = rally_fall([SERVE, RECEPTION, SET, ATTACK, last], TEAMS, "a", _down(4.0, 14.0))
    assert (fall and fall["how"]) == how


@pytest.mark.parametrize(
    ("winner", "ending"),
    [
        ("b", _down(4.0, 14.0)),  # that team won: the landing was read wrongly
        ("a", _down(4.0, 19.5, "out")),
        ("a", _down(4.0, 14.0, "touch_out")),
        ("b", _down(4.0, 7.0, "net")),
        ("a", None),
    ],
)
def test_no_fall(winner, ending) -> None:
    assert rally_fall([SERVE, RECEPTION, SET, ATTACK], TEAMS, winner, ending) is None


def test_an_unknown_winner_does_not_hide_a_fall_but_an_unknown_side_does() -> None:
    assert rally_fall([SERVE], TEAMS, None, _down(4.0, 3.0)) is not None
    tag = _act("serve", "b", 0.0)
    tag.side = None
    assert rally_fall([tag], TEAMS, "b", _down(4.0, 3.0)) is None


def test_every_ball_over_the_net_is_held_at_most_once() -> None:
    dig = _act("dig", "b", 4.5, (8.0, 16.0))
    rally = [SERVE, RECEPTION, SET, ATTACK, _act("block", "b", 3.9), dig, _act("over", "b", 6.0)]
    held = rally_held(rally, "a", FPS)
    assert [(h["team_id"], h["hit"]["kind"]) for h in held] == [("a", "serve"), ("b", "attack")]
    # The place of the dig, not of the block, from the side of its team.
    # DE: Der Ort der Abwehr, nicht des Blocks, von der Seite des Teams.
    assert held[1]["at"] == {"x_m": 1.0, "y_m": 2.0}


@pytest.mark.parametrize(("winner", "count"), [("a", 1), ("b", 2), (None, 1)])
def test_the_last_ball_is_held_only_by_the_winner(winner, count) -> None:
    rally = [SERVE, RECEPTION, SET, ATTACK, _act("dig", "b", 4.5)]
    assert len(rally_held(rally, winner, FPS)) == count
    blocked = [SERVE, RECEPTION, SET, ATTACK, _act("block", "b", 3.9)]
    assert len(rally_held(blocked, "b", FPS)) == 1  # a block alone holds nothing


def test_a_first_touch_that_cannot_be_the_first_has_no_place() -> None:
    assert rally_held([SERVE, SET, ATTACK, _act("dig", "b", 4.5)], "a", FPS) == []


def test_a_touch_that_was_not_answered_is_not_held() -> None:
    assert rally_held([SERVE, RECEPTION], "b", FPS) == []
    assert rally_held([SERVE], "b", FPS) == []
