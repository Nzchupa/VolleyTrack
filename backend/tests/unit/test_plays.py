"""Winner of a rally from the landing and the next serve (SPEC §5.8b).

DE: Gewinner eines Ballwechsels aus dem Aufprall und dem nächsten Aufschlag.
"""

from __future__ import annotations

from volleytrack.services.plays import RallySpan, _check_with_next_serve, serving_team, windows

FPS = 30.0


def _play(server: str | None, winner: str | None = None) -> dict:
    touches = []
    if server:
        touches = [
            {"kind": "serve", "team_id": server, "side": 0, "stand_m": None, "z_m": 0.4},
            {"kind": "reception", "team_id": "x", "side": 1},
        ]
    by = "landing" if winner else None
    return {"touches": touches, "winner": {"team_id": winner, "by": by, "confidence": 0.7}}


def _winners(plays: list[dict], starts=(0, 900, 1800), **spans) -> list[tuple]:
    rallies = [RallySpan(str(k), s, s + 300, {}) for k, s in enumerate(starts[: len(plays)])]
    if spans:
        rallies[1] = RallySpan("1", starts[1], starts[1] + 300, {}, **spans)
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
