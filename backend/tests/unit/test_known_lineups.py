"""Who was on the court, from the share of each rally they were seen for (SPEC §5.9i).

DE: Wer auf dem Feld stand, aus dem gesehenen Anteil je Ballwechsel.
"""

from __future__ import annotations

from volleytrack.services.oncourt import known_lineups

SIX = (1, 2, 3, 4, 5, 6)


def seen(*numbers: int, share: float = 1.0) -> dict[int, float]:
    return dict.fromkeys(numbers, share)


def test_six_seen_are_the_whole_lineup() -> None:
    assert known_lineups([seen(*SIX), seen(*SIX[:5])], [1, 1]) == [
        {"numbers": list(SIX), "full": True},
        {"numbers": list(SIX[:5]), "full": False},
    ]


def test_seven_at_once_are_a_wrong_number() -> None:
    [lineup] = known_lineups([{**seen(*SIX), 9: 0.4}], [1])
    assert lineup == {"numbers": list(SIX), "full": False}


def test_a_short_gap_is_filled() -> None:
    gap = seen(*SIX[:5])
    for missing in (1, 2):
        lineups = known_lineups([seen(*SIX), *[gap] * missing, seen(*SIX)], [1] * (missing + 2))
        assert all(lineup["full"] for lineup in lineups)
    # Three rallies away: may have been replaced (DE: drei fehlen: vielleicht ersetzt).
    lineups = known_lineups([seen(*SIX), gap, gap, gap, seen(*SIX)], [1] * 5)
    assert [lineup["full"] for lineup in lineups] == [True, False, False, False, True]


def test_no_gap_is_filled_across_sets_or_by_guessing() -> None:
    gap = seen(*SIX[:5])
    assert not known_lineups([seen(*SIX), gap, seen(*SIX)], [1, 2, 2])[1]["full"]
    # Two could be the sixth player (DE: zwei kommen als sechster Spieler infrage).
    around = seen(1, 2, 3, 4, 6, 7)
    assert known_lineups([around, gap, around], [1, 1, 1])[1]["numbers"] == list(SIX[:5])


def test_a_substitute_takes_the_place() -> None:
    other = seen(1, 2, 3, 4, 5, 9)
    lineups = known_lineups([seen(*SIX), other, other, seen(*SIX)], [1] * 4)
    assert [lineup["numbers"][-1] for lineup in lineups] == [6, 9, 9, 6]
    assert all(lineup["full"] for lineup in lineups)
