"""Search for short rallies in the pauses (SPEC §5.8d), on made-up signals."""

from __future__ import annotations

from volleytrack.cv.missed import USUAL_PAUSE_S, long_pauses, quiet_rallies, usual_pause_s

FPS = 10.0


def test_usual_pause_ignores_breaks_and_needs_enough_pauses() -> None:
    assert usual_pause_s([12, 14, 16, 18, 20, 180]) == 16
    assert usual_pause_s([5, 5]) == USUAL_PAUSE_S


def test_only_pauses_with_room_are_searched() -> None:
    # Six pauses of 15 s, one of 40 s (DE: sechs Pausen von 15 s, eine von 40 s).
    rallies, at = [], 500
    for pause in (150, 150, 150, 400, 150, 150, 150):
        rallies.append((at, at + 80))
        at += 80 + pause
    rallies.append((at, at + 80))
    inner = long_pauses(rallies, fps=FPS, last_frame=at + 100)
    # The start of the video, then the long one; 2 s after the last rally are too short.
    assert inner == [(10, 490), (rallies[3][1] + 10, rallies[4][0] - 10)]
    assert long_pauses([], fps=FPS, last_frame=100) == []


def test_movement_or_a_ball_marks_a_place() -> None:
    pauses = [(0, 400)]
    still = dict.fromkeys(range(401), 0.2)
    assert quiet_rallies(pauses, still, [], fps=FPS) == []
    # Two seconds of quick steps: too short for the normal search (DE: zu kurz für die Suche).
    moving = still | dict.fromkeys(range(100, 121), 1.0)
    assert quiet_rallies(pauses, moving, [], fps=FPS) == [(100, 121)]
    ball = [*range(200, 225), 300]  # one sighting alone is noise
    assert quiet_rallies(pauses, still, ball, fps=FPS) == [(200, 224)]
    # Both at once are one place (DE: beides zugleich ist eine Stelle).
    assert quiet_rallies(pauses, moving, list(range(110, 140)), fps=FPS) == [(100, 139)]
