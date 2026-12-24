"""Kept results: the same numbers as a full run, and only what changed is worked out again.

DE: Aufgehobene Ergebnisse: gleiche Zahlen wie ein voller Lauf, neu nur das Geänderte.
"""

from __future__ import annotations

from dataclasses import asdict

import numpy as np
import pytest
from test_jumps import FPS as JUMP_FPS
from test_jumps import jumping, skeletons, view  # noqa: F401 - fixture
from test_touches import ATTACK, COURT, FPS, PLAYERS, RECEPTION, SERVE, SET, H, W, _fly, _project

from volleytrack.cv.jumps import find_jumps
from volleytrack.cv.reuse import KEEP_RUNS, Kept, key_of
from volleytrack.cv.touches import PeopleIndex
from volleytrack.services.plays import RallySpan, find_plays


def test_key_tells_inputs_apart() -> None:
    a = np.arange(6.0)
    assert key_of("x", a, 1) == key_of("x", a.copy(), 1)
    others = [a.reshape(2, 3), a.astype(np.float32), a + 1e-12]
    assert len({key_of("x", b, 1) for b in [a, *others]}) == 4
    assert key_of("x", "ab", "c") != key_of("x", "a", "bc")
    assert key_of(a[::2]) == key_of(np.array([0.0, 2.0, 4.0]))


def test_unused_results_leave_after_some_runs(tmp_path) -> None:
    path = tmp_path / "kept.gz"
    kept = Kept(path)
    kept["old"], kept["new"] = 1, {"x": 0.1 + 0.2}
    kept.save()
    for _ in range(KEEP_RUNS):
        kept = Kept(path)
        assert "old" in kept
        assert kept["new"] == {"x": 0.1 + 0.2}
        kept.save()
    kept = Kept(path)
    kept.save()
    assert "old" not in Kept(path)
    assert "new" in Kept(path)


def test_a_broken_file_is_no_file(tmp_path) -> None:
    path = tmp_path / "kept.gz"
    kept = Kept(path)
    kept["a"] = 1
    kept.save()
    whole = path.read_bytes()
    # Cut off, and with damaged bytes in the middle (DE: abgeschnitten und mittendrin defekt).
    for broken in (whole[:20], whole[:10] + b"\xff" * 8 + whole[18:]):
        path.write_bytes(broken)
        assert "a" not in Kept(path)


def test_jumps_of_unchanged_people_are_kept(view, tmp_path) -> None:  # noqa: F811
    court, camera = view
    rows = []
    for no, height_m in (("7", 0.5), ("8", 0.7)):
        person = skeletons(camera, *jumping(height_m), noise_px=1.0, seed=int(no))
        rows += [{**row, "track_id": no} for row in person]

    def run(rows):
        kept = Kept(tmp_path / "kept.gz")
        found = find_jumps(rows, court, camera, fps=JUMP_FPS, kept=kept)
        kept.save()
        return found, kept.hits, kept.misses

    full = find_jumps(rows, court, camera, fps=JUMP_FPS)
    assert len(full) == 2
    assert run(rows) == (full, 0, 2)
    assert run(rows) == (full, 2, 0)
    # The second person gets another number: only they are looked at again.
    split = [{**row, "track_id": "9"} if row["track_id"] == "8" else row for row in rows]
    found, hits, misses = run(split)
    assert (hits, misses) == (1, 1)
    assert [asdict(j) for j in found] == [
        asdict(j) for j in find_jumps(split, court, camera, fps=JUMP_FPS)
    ]
    assert run(rows) == (full, 2, 0)  # undone


@pytest.fixture(scope="module")
def match():
    """Two equal rallies 40 s apart, six people (DE: zwei gleiche Ballwechsel, sechs Personen)."""
    times, pixels = _fly([SERVE, RECEPTION, SET, ATTACK, (4.1, 6.0, 3.0, 0.105)])
    ball, rows = [], []
    for start in (300, 1500):
        frames = np.round(times * FPS).astype(int) + start
        ball += [
            {"frame_idx": int(f), "x_px": float(x), "y_px": float(y)}
            for f, (x, y) in zip(frames, pixels, strict=True)
        ]
        for track, x, y, _reach in PLAYERS:
            (foot, head) = _project([(x, y, 0.0), (x, y, 1.9)])
            half = (foot[1] - head[1]) / 6
            rows += [
                (f, track, foot[0] - half, head[1], foot[0] + half, foot[1])
                for f in range(start - 60, start + 220)
            ]
    return ball, np.array(rows)


def _plays(match, kept, *, renamed=None, teams=None):
    ball, rows = match
    tracks = rows[:, 1].astype(int)
    if renamed:  # (old, first frame, new)
        tracks[(tracks == renamed[0]) & (rows[:, 0] >= renamed[1])] = renamed[2]
    people = PeopleIndex(rows[:, 0].astype(int), tracks, rows[:, 2:], None, COURT, fps=FPS)
    info = {no: {"team_id": "a" if no < 10 else "b", "number": no} for no in set(tracks.tolist())}
    for no, number in (teams or {}).items():
        info[no]["number"] = number
    return find_plays(
        [RallySpan(k, s, s + 130, {"a": 0, "b": 1}) for k, s in (("one", 300), ("two", 1500))],
        ball,
        people,
        COURT,
        fps=FPS,
        width_px=W,
        height_px=H,
        tracks=info,
        kept=kept,
    )


def test_only_rallies_with_changed_people_are_read_again(match, tmp_path) -> None:
    def run(**changes):
        kept = Kept(tmp_path / "kept.gz")
        found = _plays(match, kept, **changes)
        kept.save()
        assert found == _plays(match, None, **changes)
        return found, (kept.hits, kept.misses)

    first, counts = run()
    assert counts == (0, 2)
    assert len(first["one"]["touches"]) >= 3
    assert run() == (first, (2, 0))
    # A new jersey number moves nobody, but it shows in the result.
    numbered, counts = run(teams={11: 77})
    assert counts == (2, 0)
    assert 77 in [touch["number"] for touch in numbered["one"]["touches"]]
    # A cut in the break before the second rally changes the people of that one only.
    assert run(renamed=(11, 1000, 99))[1] == (1, 1)
    assert run() == (first, (2, 0))
