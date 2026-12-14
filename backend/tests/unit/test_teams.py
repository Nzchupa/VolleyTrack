"""Tests for cv/teams.py (colour difference + team assignment).

DE: Tests für cv/teams.py (Farbdifferenz + Teamzuordnung).
"""

from __future__ import annotations

import pytest

from volleytrack.cv.teams import assign_teams, delta_e_2000, hex_to_lab


def test_delta_e_2000_known_reference() -> None:
    # Sharma et al. CIEDE2000 reference pair (expected ΔE2000 = 2.0425).
    lab1 = (50.0, 2.6772, -79.7751)
    lab2 = (50.0, 0.0, -82.7485)
    assert delta_e_2000(lab1, lab2) == pytest.approx(2.0425, abs=1e-3)


def test_delta_e_2000_identical_is_zero() -> None:
    lab = (55.0, 12.0, -33.0)
    assert delta_e_2000(lab, lab) == pytest.approx(0.0, abs=1e-9)


def test_assign_teams_by_colour() -> None:
    teams = [
        {"name": "A", "primary": hex_to_lab("#E53935"), "libero": None},
        {"name": "B", "primary": hex_to_lab("#1E88E5"), "libero": None},
    ]
    track_colors = {
        "t1": hex_to_lab("#E53935"),  # red → A
        "t2": hex_to_lab("#1E88E5"),  # blue → B
    }
    result = assign_teams(track_colors, teams)
    assert result["t1"]["team"] == "A"
    assert result["t2"]["team"] == "B"
    assert result["t1"]["confidence"] > 0.5
    assert result["t2"]["confidence"] > 0.5
