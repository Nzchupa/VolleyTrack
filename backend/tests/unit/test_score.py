"""Unit tests for the derived match score (SPEC §5.8a).

DE: Unit-Tests für den abgeleiteten Spielstand.
"""

from __future__ import annotations

from volleytrack.services.score import (
    RallyInput,
    compute_score,
    set_is_won,
    set_target,
    zone_one_number,
)

A, B = "team-a", "team-b"


def _rallies(winners: str, **overrides: dict) -> list[RallyInput]:
    """Build rallies from a string like "AAB-" (A/B = point winner, "-" = unknown)."""
    teams = {"A": A, "B": B, "-": None}
    rallies = [RallyInput(id=str(i), point_team_id=teams[c]) for i, c in enumerate(winners)]
    for index, fields in overrides.items():
        for key, value in fields.items():
            setattr(rallies[int(index)], key, value)
    return rallies


def test_set_rules() -> None:
    assert set_target(1) == 25
    assert set_target(5) == 15
    assert set_is_won((25, 23), 1) == 0
    assert set_is_won((25, 24), 1) is None
    assert set_is_won((26, 28), 2) == 1
    assert set_is_won((15, 13), 5) == 0
    assert set_is_won((15, 13), 4) is None


def test_points_accumulate_and_unknown_winner_keeps_score() -> None:
    result = compute_score(_rallies("AB-A"), A, B)
    assert [r.points_after for r in result.rallies] == [(1, 0), (1, 1), (1, 1), (2, 1)]
    assert result.rallies[3].points_before == (1, 1)
    assert result.sets[0].finished is False


def test_set_ends_at_25_with_two_point_lead_and_next_set_starts() -> None:
    result = compute_score(_rallies("A" * 25 + "B"), A, B)
    assert result.rallies[24].set_ended is True
    assert result.rallies[24].set_winner_team_id == A
    assert result.rallies[24].sets_after == (1, 0)
    assert result.rallies[25].set_no == 2
    assert result.rallies[25].points_after == (0, 1)
    assert result.sets_won == (1, 0)
    assert [s.points for s in result.sets] == [(25, 0), (0, 1)]


def test_deuce_needs_two_points() -> None:
    winners = "AB" * 24 + "A" + "B" + "B" + "B"  # 24:24, 25:24, 25:25, 25:26, 25:27
    result = compute_score(_rallies(winners), A, B)
    assert result.rallies[-1].points_after == (25, 27)
    assert result.rallies[-1].set_ended is True
    assert result.sets_won == (0, 1)


def test_fifth_set_goes_to_15() -> None:
    winners = ("A" * 25 + "B" * 25) * 2 + "A" * 15
    result = compute_score(_rallies(winners), A, B)
    assert result.rallies[-1].set_no == 5
    assert result.rallies[-1].set_ended is True
    assert result.sets_won == (3, 2)


def test_manual_set_start_override_and_continue() -> None:
    # A new set forced at rally 2 although 2:0 is not a finished set.
    forced = compute_score(_rallies("AAB", **{"2": {"set_start": True}}), A, B)
    assert forced.rallies[2].set_no == 2
    assert forced.rallies[2].points_after == (0, 1)
    assert forced.sets[0].finished is False

    # The rules end the set at 25:0 but the owner says it went on (e.g. a training to 30).
    winners = "A" * 26
    kept = compute_score(_rallies(winners, **{"25": {"set_start": False}}), A, B)
    assert kept.rallies[25].set_no == 1
    assert kept.rallies[25].points_after == (26, 0)
    assert kept.sets_won == (1, 0)


def test_lineup_marker_starts_a_set_unless_overridden() -> None:
    marked = compute_score(_rallies("AA", **{"1": {"lineup_set_start": True}}), A, B)
    assert marked.rallies[1].set_no == 2
    ignored = compute_score(
        _rallies("AA", **{"1": {"lineup_set_start": True, "set_start": False}}), A, B
    )
    assert ignored.rallies[1].set_no == 1


def test_server_follows_previous_point_and_side_out_rotates() -> None:
    rallies = _rallies("ABBA", **{"0": {"serving_team_id": A, "serving_source": "auto"}})
    result = compute_score(rallies, A, B)
    servers = [r.serving_team_id for r in result.rallies]
    assert servers == [A, A, B, B]
    assert result.rallies[0].serving_source == "auto"
    assert result.rallies[1].serving_source == "previous_point"
    # Rally 1: B wins on A's serve → B rotates; rally 3: A wins on B's serve → A rotates.
    assert result.rallies[1].rotation == (0, 1)
    assert result.rallies[3].rotation == (1, 1)


def test_manual_server_wins_over_previous_point() -> None:
    rallies = _rallies("AA", **{"1": {"serving_team_id": B, "serving_source": "manual"}})
    result = compute_score(rallies, A, B)
    assert result.rallies[1].serving_team_id == B
    assert result.rallies[1].serving_source == "manual"


def test_rotation_resets_each_set() -> None:
    winners = "B" + "A" * 25 + "B"
    rallies = _rallies(winners, **{"0": {"serving_team_id": A, "serving_source": "manual"}})
    result = compute_score(rallies, A, B)
    assert result.rallies[1].rotation == (1, 1)
    assert result.rallies[-1].set_no == 2
    assert result.rallies[-1].rotation == (0, 0)


def test_zone_one_number_rotates_clockwise() -> None:
    zones = {"1": 7, "2": 3, "3": 10, "4": 1, "5": 12, "6": 5}
    assert zone_one_number(zones, 0) == 7
    assert zone_one_number(zones, 1) == 3
    assert zone_one_number(zones, 5) == 5
    assert zone_one_number(zones, 6) == 7
    assert zone_one_number({}, 0) is None


def test_set_can_be_marked_without_any_points() -> None:
    marked = compute_score(_rallies("---", **{"2": {"set_start": True}}), A, B)
    assert [r.set_no for r in marked.rallies] == [1, 1, 2]
    warm_up = compute_score(_rallies("--A", **{"2": {"lineup_set_start": True}}), A, B)
    assert [r.set_no for r in warm_up.rallies] == [1, 1, 1]
