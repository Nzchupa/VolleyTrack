"""Tests for cv/rallies.py.

DE: Tests für cv/rallies.py.
"""

from __future__ import annotations

from volleytrack.cv.rallies import detect_rallies


def _activity(frames_spec: list[tuple[int, int, float]]) -> dict[int, float]:
    """Build an activity dict from (start_frame, end_frame, value) segments."""
    activity: dict[int, float] = {}
    for start, end, value in frames_spec:
        for frame in range(start, end):
            activity[frame] = value
    return activity


def test_detect_rallies_basic() -> None:
    fps = 10.0
    activity = _activity([(0, 20, 0.0), (20, 70, 2.0), (70, 90, 0.0)])
    rallies = detect_rallies(activity, fps=fps)
    assert len(rallies) == 1
    assert rallies[0].frame_start == 20
    assert rallies[0].frame_end == 70


def test_detect_rallies_merges_small_gap() -> None:
    fps = 10.0
    activity = _activity([(0, 30, 2.0), (30, 42, 0.0), (42, 72, 2.0)])
    rallies = detect_rallies(activity, fps=fps, end_duration_s=1.0, merge_gap_s=1.5)
    assert len(rallies) == 1
    assert rallies[0].frame_start == 0
    assert rallies[0].frame_end == 71


def test_serving_teams_picks_team_behind_end_line() -> None:
    from volleytrack.cv.rallies import base_track_no, serving_teams

    positions = [
        # Track 1 (team A) stands behind the end line just before rally 1 starts.
        # DE: Track 1 (Team A) steht kurz vor Ballwechsel 1 hinter der Grundlinie.
        {"frame_idx": 98, "track_id": "1", "x_m": 2.0, "y_m": -1.0},
        {"frame_idx": 100, "track_id": "2", "x_m": 4.0, "y_m": 12.0},
        # Rally 2: a split track of team B behind the far end line.
        {"frame_idx": 300, "track_id": "2b", "x_m": 4.0, "y_m": 19.5},
    ]
    track_teams = {"1": "A", "2": "B", "2b": "B"}
    teams = serving_teams([(100, 200), (300, 400), (600, 700)], positions, track_teams, fps=25.0)
    assert teams == ["A", "B", None]
    assert base_track_no("12a") == 12
    assert base_track_no("m3") is None
