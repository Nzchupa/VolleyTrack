"""Tests for cv/teams.py (colour difference + team assignment).

DE: Tests für cv/teams.py (Farbdifferenz + Teamzuordnung).
"""

from __future__ import annotations

import pytest

from volleytrack.cv.teams import assign_teams, assign_teams_by_side, delta_e_2000, hex_to_lab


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


def test_sample_jersey_colors_single_pass(tmp_path) -> None:
    # Left half red, right half blue; one track per half. The video is read once.
    # DE: Links rot, rechts blau; ein Track pro Hälfte. Das Video wird einmal gelesen.
    import cv2
    import numpy as np

    from volleytrack.cv.teams import delta_e_2000, hex_to_lab, sample_jersey_colors

    path = tmp_path / "halves.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 25.0, (160, 120))
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    frame[:, :80] = (0, 0, 255)
    frame[:, 80:] = (255, 0, 0)
    for _ in range(50):
        writer.write(frame)
    writer.release()

    rows = [
        {"track_id": tid, "frame_idx": f, "x1": x, "y1": 10, "x2": x + 60, "y2": 110}
        for f in range(5, 45)
        for tid, x in (("a", 10), ("b", 90))
    ]
    calls: list[tuple[int, int]] = []
    colours = sample_jersey_colors(
        path, rows, fps=25.0, progress_callback=lambda d, t: calls.append((d, t))
    )
    assert delta_e_2000(colours["a"], hex_to_lab("#FF0000")) < 10
    assert delta_e_2000(colours["b"], hex_to_lab("#0000FF")) < 10
    assert calls[-1] == (34, 34)  # 30 samples per track → last planned frame 34
    assert all(done <= total for done, total in calls)


def _team(name: str, hex_color: str) -> dict:
    return {"name": name, "primary": hex_to_lab(hex_color), "libero": None}


def test_teams_by_side_when_kits_look_alike() -> None:
    # Both teams in black: colour cannot split them, the side of the net does.
    black = hex_to_lab("#111111")
    near = {"1": True, "2": True, "3": False, "4": False}
    colours = {k: black for k in near}
    result = assign_teams_by_side(
        near, colours, _team("A", "#101010"), _team("B", "#121212"), near_team="B"
    )
    assert {k: v["team"] for k, v in result.items()} == {"1": "B", "2": "B", "3": "A", "4": "A"}


def test_teams_by_side_uses_colours_to_find_the_near_team() -> None:
    red, blue = hex_to_lab("#d02020"), hex_to_lab("#2030d0")
    near = {"1": True, "2": False}
    result = assign_teams_by_side(
        near, {"1": blue, "2": red}, _team("R", "#d02020"), _team("B", "#2030d0")
    )
    assert result["1"]["team"] == "B" and result["2"]["team"] == "R"


def test_clear_colour_overrules_the_side() -> None:
    # After a side switch the calibration's near team is wrong; distinct kits fix it.
    blue = hex_to_lab("#2030d0")
    result = assign_teams_by_side(
        {"1": True}, {"1": blue}, _team("R", "#d02020"), _team("B", "#2030d0"), near_team="R"
    )
    assert result["1"]["team"] == "B"
