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
