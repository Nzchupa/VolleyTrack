"""Points per rotation (SPEC §5.9) and the team frame after side switches (SPEC §5.6d).

DE: Punkte je Rotation und der Team-Rahmen nach Seitenwechseln.
"""

from __future__ import annotations

import numpy as np

from volleytrack.cv.sides import swapped, turn
from volleytrack.cv.teams import net_sides
from volleytrack.services.score import RallyInput, compute_score, rotated_zones, rotation_table

A, B = "team-a", "team-b"
ZONES = {"1": 7, "2": 3, "3": 10, "4": 1, "5": 12, "6": 5}


def _table(winners: str, *, first_server: str | None = A, lineup=None, set_starts=()):
    teams = {"A": A, "B": B, "-": None}
    rallies = [
        RallyInput(id=str(i), point_team_id=teams[c], set_start=True if i in set_starts else None)
        for i, c in enumerate(winners)
    ]
    for i in (0, *set_starts):
        rallies[i].serving_team_id = first_server
        rallies[i].serving_source = "manual" if first_server else None
    states = compute_score(rallies, A, B).rallies
    known = lineup or [(None, None)] * len(rallies)
    return rotation_table(rallies, states, known, (A, B))


def test_points_go_to_the_rotation_the_rally_was_played_in() -> None:
    # A serves and wins, loses; B serves and loses (side-out, A rotates); A wins again.
    team_a, team_b = _table("ABAA")
    first, second = team_a["sets"][0]["rows"][:2]
    assert (first["won"], first["lost"]) == (2, 1)
    assert (first["serve_won"], first["serve_lost"]) == (1, 1)
    # The side-out itself was won in the old rotation, on the other team's serve.
    assert (first["receive_won"], first["receive_lost"]) == (1, 0)
    assert (second["won"], second["serve_won"], second["lost"]) == (1, 1, 0)
    assert [r["won"] + r["lost"] for r in team_b["sets"][0]["rows"]] == [2, 2, 0, 0, 0, 0]


def test_unsure_rotations_are_reported() -> None:
    in_set = _table("A-B-")[0]["sets"][0]
    assert in_set["missing_points"] == 1  # nothing follows the last one
    assert in_set["unknown_serve"] is False
    assert _table("AB", first_server=None)[0]["sets"][0]["unknown_serve"] is True


def test_total_adds_sets_up_by_the_player_in_zone_one() -> None:
    turned = rotated_zones(ZONES, 1)
    assert (turned["1"], turned["6"]) == (3, 7)
    # Set 2 starts one rotation further: its rotation 0 is rotation 1 of set 1.
    lineup = [((ZONES, 0), None)] * 2 + [((turned, 0), None)] * 2
    team_a, team_b = _table("AAAA", lineup=lineup, set_starts=(2,))
    assert {row["zones"]["1"]: row["won"] for row in team_a["total"]} == {7: 2, 3: 2}
    assert team_b["total"] is None
    # One set without a lineup: the sets cannot be added up.
    assert _table("AAAA", lineup=lineup[:2] + [(None, None)] * 2, set_starts=(2,))[0][
        "total"
    ] is None  # fmt: skip


def test_lineup_entered_in_the_middle_of_a_set() -> None:
    # A has rotated once when the lineup is entered: zone 1 then is its rotation 1.
    rows = _table("BAA", lineup=[(None, None), (None, None), ((ZONES, 1), None)])[0]["sets"][0][
        "rows"
    ]
    assert [row["zones"]["1"] for row in rows[:3]] == [5, 7, 3]


def test_player_keeps_the_side_through_a_switch() -> None:
    frames = np.array([0, 99, 100, 199, 200])
    assert swapped(frames, [200, 100]).tolist() == [False, False, True, True, False]
    assert not swapped(frames, []).any()

    # One track: near half until frame 100, far half after it, longer there.
    frames = np.arange(300)
    x_m = np.full(300, 2.0)
    y_m = np.where(frames < 100, 4.0, 14.0)
    assert net_sides({"1": (frames / 25, x_m, y_m)}) == {"1": False}
    assert net_sides({"1": (frames / 25, *turn(x_m, y_m, swapped(frames, [100])))}) == {"1": True}
