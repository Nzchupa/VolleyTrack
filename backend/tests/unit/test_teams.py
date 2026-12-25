"""Tests for cv/teams.py (colour difference + team assignment).

DE: Tests für cv/teams.py (Farbdifferenz + Teamzuordnung).
"""

from __future__ import annotations

import pytest

from volleytrack.cv.teams import (
    assign_teams,
    assign_teams_by_side,
    delta_e_2000,
    hex_to_lab,
    near_team_of,
    net_sides,
)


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


def test_colours_entered_wrongly_move_nobody_over_the_net() -> None:
    # Both kits are closer to the red entered for the far team: colour tells nothing.
    # DE: Beide Trikots liegen näher am Rot des hinteren Teams: die Farbe sagt nichts.
    red = hex_to_lab("#d04040")
    near = {str(k): k < 5 for k in range(10)}
    result = assign_teams_by_side(
        near, dict.fromkeys(near, red), _team("G", "#22c55e"), _team("R", "#ff0000"), near_team="G"
    )
    assert {k for k, v in result.items() if v["team"] == "G"} == {"0", "1", "2", "3", "4"}


def test_a_side_switch_is_followed_only_from_when_it_happened() -> None:
    red, blue = hex_to_lab("#d02020"), hex_to_lab("#2030d0")
    near = {f"{t}{k}": k < 3 for t in "ab" for k in range(6)}
    # Before the switch (a) red plays near, after it (b) blue does.
    # DE: Vor dem Wechsel (a) spielt Rot vorn, danach (b) Blau.
    colours = {no: red if near[no] == (no[0] == "a") else blue for no in near}
    result = assign_teams_by_side(
        near,
        colours,
        _team("R", "#d02020"),
        _team("B", "#2030d0"),
        near_team="R",
        times_s={no: 0.0 if no[0] == "a" else 600.0 for no in near},
    )
    assert all((v["team"] == "R") == (colours[no] == red) for no, v in result.items())


def _path(t0: float, t1: float, x: float, y: float):
    import numpy as np

    ts = np.linspace(t0, t1, 10)
    return ts, np.full(10, x), np.full(10, y)


def test_net_sides_ignore_points_at_the_net() -> None:
    import numpy as np

    # Mostly on the near half, a few frames just over the centre line at the net.
    # DE: Meist vorne, ein paar Frames knapp über der Mittellinie am Netz.
    ts = np.linspace(0, 10, 20)
    ys = np.array([5.0] * 8 + [9.3] * 12)
    sides = net_sides({"1": (ts, np.full(20, 4.0), ys)})
    assert sides == {"1": True}


def test_net_only_track_takes_the_side_of_its_neighbour() -> None:
    tracks = {
        "far": _path(0.0, 5.0, 4.0, 12.0),  # far half, ends at (4, 12) at 5 s
        "net": _path(6.0, 8.0, 4.5, 9.2),  # then only at the net, slightly on the far side
        "near": _path(6.0, 8.0, 1.0, 8.8),  # another player at the net, no neighbour
    }
    tracks["far"][2][-1] = 10.5  # walks to the net before the box is lost
    sides = net_sides(tracks)
    assert sides["far"] is False
    assert sides["net"] is False
    assert sides["near"] is True  # no neighbour → median of its points


def test_near_team_from_known_teams() -> None:
    near = {"1": True, "2": True, "3": False, "4": False}
    assert near_team_of(near, {"1": "b", "2": "b", "3": "a"}, ("a", "b")) == "b"
    assert near_team_of(near, {"1": "a", "2": "a", "3": "a"}, ("a", "b")) == "a"
    assert near_team_of(near, {"1": "x"}, ("a", "b")) is None
