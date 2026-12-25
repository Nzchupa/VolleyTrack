"""Second look at the rallies found from movement (SPEC §5.8).

DE: Zweiter Blick auf die Ballwechsel aus der Bewegung.
"""

from __future__ import annotations

from volleytrack.cv.rally_check import check_rallies, people_on_court

FPS = 30
# Two ordinary rallies with a ball, 40 s apart (DE: zwei gewöhnliche Ballwechsel mit Ball).
FIRST, SECOND = (600, 1200), (2400, 3000)


def _s(start_s: float, end_s: float) -> tuple[int, int]:
    return round(start_s * FPS), round(end_s * FPS)


def _check(rallies, runs=(), empty=()):
    ball = sorted({f for a, b in [FIRST, SECOND, *runs] for f in range(a, b + 1)})
    people = {f: 0 if any(a <= f <= b for a, b in empty) else 12 for f in range(0, 3600)}
    return check_rallies(sorted([FIRST, SECOND, *rallies]), ball, people, fps=FPS)


def test_ordinary_rallies_stay() -> None:
    assert _check([]) == [FIRST, SECOND]
    # A quiet one with room before it may be a serve nobody saw (DE: kann echt sein).
    assert _s(55, 62) in _check([_s(55, 62)])


def test_joy_after_the_point_is_no_rally() -> None:
    assert _check([_s(43, 50)]) == [FIRST, SECOND]


def test_coming_back_from_a_time_out_is_no_rally() -> None:
    empty = [_s(48, 58)]
    assert _check([_s(59, 69)], empty=empty) == [FIRST, SECOND]
    # The balls hit then are none either (DE: auch die Bälle danach nicht).
    assert _check([], runs=[_s(62, 67)], empty=empty) == [FIRST, SECOND]
    # Really played, whatever the court looked like before (DE: doch gespielt).
    assert len(_check([_s(59, 69)], runs=[_s(60, 68)], empty=empty)) == 3


def test_a_rally_begins_with_the_flight_of_its_serve() -> None:
    runs = [_s(77, 80)]
    assert _check([], runs=runs) == [FIRST, (77 * FPS, SECOND[1])]
    # A ball rolled back earlier in the pause is not the serve (DE: zurückgerollter Ball).
    assert _check([], runs=[_s(70, 72)]) == [FIRST, SECOND]


def test_an_ace_is_found_by_its_flight() -> None:
    # Only the joy after it was seen as movement (DE: nur der Jubel war Bewegung).
    assert _check([_s(60, 66)], runs=[_s(54, 56)]) == [FIRST, _s(54, 66), SECOND]
    # Nobody moved at all (DE: niemand bewegte sich).
    assert _check([], runs=[_s(55, 60)]) == [FIRST, _s(55, 60), SECOND]


def test_without_a_ball_track_nothing_changes() -> None:
    spans = [FIRST, _s(43, 50), SECOND]
    assert check_rallies(spans, [], {}, fps=FPS) == spans
    assert check_rallies([], [1, 2], {}, fps=FPS) == []


def test_people_on_court() -> None:
    rows = [
        {"frame_idx": 0, "x_m": 4.0, "y_m": 5.0, "visible": True},
        {"frame_idx": 0, "x_m": 14.0, "y_m": 5.0, "visible": True},
        {"frame_idx": 1, "x_m": 4.0, "y_m": 5.0, "visible": False},
    ]
    assert people_on_court(rows) == {0: 1, 1: 0}
