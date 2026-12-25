"""Winner of a rally from the landing and the next serve (SPEC §5.8b).

DE: Gewinner eines Ballwechsels aus dem Aufprall und dem nächsten Aufschlag.
"""

from __future__ import annotations

from volleytrack.services.plays import (
    RallySpan,
    _check_with_next_serve,
    servers,
    serving_team,
    windows,
)

FPS = 30.0


def _play(server: str | None, winner: str | None = None) -> dict:
    touches = []
    if server:
        touches = [
            {
                "kind": "serve",
                "team_id": server,
                "side": 0,
                "stand_m": None,
                "z_m": 0.4,
                "frame": 0,
            },
            {"kind": "reception", "team_id": "x", "side": 1},
        ]
    by = "landing" if winner else None
    return {"touches": touches, "winner": {"team_id": winner, "by": by, "confidence": 0.7}}


def _winners(plays: list[dict], starts=(0, 900, 1800), **spans) -> list[tuple]:
    rallies = [RallySpan(str(k), s, s + 300, {}) for k, s in enumerate(starts[: len(plays)])]
    if spans:
        rallies[1] = RallySpan("1", starts[1], starts[1] + 300, {}, **spans)
    for rally, play in zip(rallies, plays, strict=True):
        for touch in play["touches"]:
            touch["frame"] = rally.frame_start + touch.get("at", 30)
    found = {str(k): play for k, play in enumerate(plays)}
    _check_with_next_serve(rallies, found, FPS)
    return [(p["winner"]["team_id"], p["winner"]["by"]) for p in plays]


def test_who_serves_next_won_the_rally() -> None:
    plays = [_play("a", "b"), _play("b"), _play("a", "a")]
    assert _winners(plays) == [("b", "both"), ("a", "next_serve"), ("a", "landing")]
    assert plays[0]["winner"]["confidence"] > plays[1]["winner"]["confidence"]


def test_the_serve_counts_more_than_the_landing_but_leaves_a_doubt() -> None:
    plays = [_play("a", "a"), _play("b")]
    assert _winners(plays)[0] == ("b", "next_serve")
    assert plays[0]["winner"]["confidence"] < 0.5


def test_a_new_set_or_a_long_break_says_nothing() -> None:
    assert _winners([_play("a"), _play("b")], set_start=True)[0] == (None, None)
    assert _winners([_play("a"), _play("b")], starts=(0, 3000))[0] == (None, None)


def test_after_a_time_out_the_next_server_counts_but_leaves_a_doubt() -> None:
    plays = [_play("a"), _play("b")]
    assert _winners(plays, starts=(0, 300 + 50 * 30))[0] == ("b", "next_serve")
    assert plays[0]["winner"]["confidence"] == 0.5


def test_a_ball_hit_across_late_in_the_rally_is_no_serve() -> None:
    late = _play("b")
    late["touches"][0]["at"] = 12 * 30
    assert _winners([_play("a"), late])[0] == (None, None)


def test_a_fast_first_ball_over_the_net_is_a_weak_sign_of_the_serve() -> None:
    fast = _play("b")
    fast["touches"][0] |= {"kind": "dig", "speed_mps": 24.0}
    plays = [_play("a"), fast]
    assert _winners(plays)[0] == ("b", "next_serve")
    assert plays[0]["winner"]["confidence"] == 0.5
    slow = _play("b")
    slow["touches"][0] |= {"kind": "dig", "speed_mps": 9.0}
    assert _winners([_play("a"), slow])[0] == (None, None)


def test_who_served_flight_then_winner_then_end_line() -> None:
    rallies = [RallySpan(str(k), k * 900, k * 900 + 300, {}) for k in range(4)]
    plays = {"1": {"server": {"team_id": "a", "sure": True}}}
    line = ["b", "b", "b", "b"]
    assert servers(rallies, plays, line, ["b", "a", None, None], FPS) == ["b", "a", "a", "b"]
    # Across a set start the winner before says nothing (DE: nicht über den Satzbeginn hinweg).
    rallies[2] = RallySpan("2", 1800, 2100, {}, set_start=True)
    assert servers(rallies, plays, line, ["b", "a", None, None], FPS)[2] == "b"


def test_a_ball_rolled_back_is_no_serve() -> None:
    alone = _play("a")
    alone["touches"].pop()
    same_side = _play("a")
    same_side["touches"][1]["side"] = 0
    assert serving_team(alone) is serving_team(same_side) is serving_team(None) is None
    assert serving_team(_play("a")) == "a"


def test_an_ace_tells_who_served() -> None:
    ace = _play("a")
    ace["touches"].pop()
    ace["touches"][0] |= {"stand_m": [4.0, -0.4], "z_m": 2.6, "speed_mps": 17.0}
    assert serving_team(ace) == "a"
    # Nobody seen behind the line, or a soft low ball: no answer.
    # DE: Niemand hinter der Linie oder ein weicher, tiefer Ball: keine Antwort.
    for change in ({"stand_m": None}, {"z_m": 0.8}, {"speed_mps": 4.0}):
        other = {"touches": [ace["touches"][0] | change]}
        assert serving_team(other) is None


def test_the_ball_of_the_next_rally_is_left_out() -> None:
    rallies = [RallySpan("0", 100, 400, {}), RallySpan("1", 420, 700, {})]
    assert windows(rallies, FPS) == [(40, 420), (400, 745)]
