"""Tests for cv/rallies.py.

DE: Tests für cv/rallies.py.
"""

from __future__ import annotations

from volleytrack.cv.rallies import activity_signal, detect_rallies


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


def test_activity_ignores_people_beside_the_court() -> None:
    # Two players moving at 2 m/s, three people standing still by the side wall:
    # with them the median would be 0.
    positions = []
    for frame in range(10):
        for track, x, speed in [("1", 3.0, 2.0), ("2", 6.0, 2.0)]:
            positions.append(
                {"frame_idx": frame, "track_id": track, "x_m": x, "y_m": 4.0,
                 "speed_mps": speed, "visible": True}
            )  # fmt: skip
        for track in ("7", "8", "9"):
            positions.append(
                {"frame_idx": frame, "track_id": track, "x_m": 11.5, "y_m": 4.0,
                 "speed_mps": 0.0, "visible": True}
            )  # fmt: skip
    activity = activity_signal(positions, fps=10.0, smooth_s=0.0)
    assert all(value == 2.0 for value in activity.values())


def test_activity_of_a_clip_shorter_than_the_window() -> None:
    # Regression: np.convolve returned more values than frames and stats crashed.
    # DE: Regression: np.convolve lieferte mehr Werte als Frames, die Statistik stürzte ab.
    positions = [
        {"frame_idx": f, "visible": True, "speed_mps": 2.0, "x_m": 4.0, "y_m": 4.0}
        for f in range(10)
    ]
    signal = activity_signal(positions, fps=25.0)
    assert list(signal) == list(range(10))
    # No dip at the start and end of the video either.
    # DE: Auch kein Abfall an Anfang und Ende des Videos.
    assert min(signal.values()) == max(signal.values()) == 2.0


def test_rally_does_not_run_across_frames_without_players() -> None:
    # 20 s without anyone visible (camera moved) between two rallies.
    # DE: 20 s ohne sichtbare Spieler (Kamera bewegt) zwischen zwei Ballwechseln.
    activity = _activity([(0, 50, 2.0), (250, 300, 2.0)])
    rallies = detect_rallies(activity, fps=10.0)
    assert [(r.frame_start, r.frame_end) for r in rallies] == [(0, 49), (250, 299)]
