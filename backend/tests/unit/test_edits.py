"""Tests for cv/edits.py (replaying the edit log, moving it to a new tracking run).

DE: Tests für cv/edits.py (Edit-Log abspielen, auf neuen Tracking-Lauf übertragen).
"""

from __future__ import annotations

import numpy as np

from volleytrack.cv.edits import TrackTable, remap_edits, replay


def _split(no: int, frame: int, new: int) -> dict:
    return {"op": "split", "track_no": no, "frame_idx": frame, "new_track_no": new}


def _merge(*nos: int) -> dict:
    return {"op": "merge", "track_nos": list(nos)}


def _assign(no: int, number: int) -> dict:
    return {"op": "assign", "track_no": no, "team_id": "t", "number": number}


def _table(*tracks: tuple[int, int, int, float]) -> TrackTable:
    """Tracks as ``(track_no, first frame, last frame, x)``; a box is 40 × 100 px."""
    frames, nos, boxes = [], [], []
    for no, first, last, x in tracks:
        for frame in range(first, last + 1):
            frames.append(frame)
            nos.append(no)
            boxes.append([x, 0.0, x + 40.0, 100.0])
    return TrackTable(np.array(frames), np.array(nos), np.array(boxes))


def test_merge_chains_share_the_first_number() -> None:
    state = replay([_merge(2, 5), _merge(1, 5)])
    nos = state.track_nos(np.array([1, 2, 5, 7]), np.zeros(4))
    assert nos.tolist() == [1, 1, 1, 7]
    assert state.raw_sources(1) == {1, 2, 5}


def test_split_then_merge_part_with_another_track() -> None:
    state = replay([_split(1, 10, 100_001), _merge(3, 100_001)])
    nos = state.track_nos(np.array([1, 1, 3]), np.array([5, 15, 30]))
    assert nos.tolist() == [1, 3, 3]


def test_split_cuts_a_merged_track() -> None:
    state = replay([_merge(1, 2), _split(1, 10, 100_001)])
    nos = state.track_nos(np.array([1, 2, 2]), np.array([5, 9, 15]))
    assert nos.tolist() == [1, 1, 100_001]


def test_old_splits_without_a_number_are_ignored() -> None:
    assert replay([{"op": "split", "track_no": 1, "frame_idx": 5}]).steps == []


def test_last_word_wins_and_merge_brings_back() -> None:
    delete, restore = ({"op": op, "track_no": 2} for op in ("delete", "restore"))
    assert replay([delete]).hidden == {2: True}
    assert replay([delete, restore]).hidden == {2: False}
    assert replay([delete, _merge(1, 2)]).hidden == {1: False}


def test_merge_keeps_the_number_of_either_track() -> None:
    assert replay([_assign(2, 9), _merge(1, 2)]).assigned == {1: ("t", 9)}
    assert replay([_assign(1, 4), _assign(2, 9), _merge(1, 2)]).assigned == {1: ("t", 4)}
    # A later assignment to the merged-away number counts for the whole track.
    # DE: Eine spätere Zuordnung zur alten Nummer gilt für den ganzen Track.
    assert replay([_merge(1, 2), _assign(2, 9)]).assigned == {1: ("t", 9)}


def test_remap_follows_the_person_not_the_number() -> None:
    old = _table((1, 0, 99, 0.0), (2, 0, 99, 500.0))
    new = _table((1, 0, 99, 500.0), (2, 0, 99, 0.0))
    [[edit]] = remap_edits(old, new, [_assign(1, 7)])
    assert edit == _assign(2, 7)


def test_remap_to_several_pieces_and_to_nobody() -> None:
    old = _table((1, 0, 99, 0.0), (2, 0, 99, 500.0))
    new = _table((8, 0, 59, 0.0), (9, 70, 99, 0.0))
    first, second = remap_edits(old, new, [_assign(1, 7), _assign(2, 8)])
    assert sorted(e["track_no"] for e in first) == [8, 9]
    assert second == []


def test_remap_split_and_what_follows() -> None:
    log = [_split(1, 50, 100_001), _assign(1, 4), _assign(100_001, 5)]
    old = _table((1, 0, 99, 0.0))
    # The new run has the same mistake: cut again.
    # DE: Der neue Lauf macht denselben Fehler: wieder schneiden.
    same = remap_edits(old, _table((3, 0, 99, 0.0)), log)
    assert same == [[_split(3, 50, 100_001)], [_assign(3, 4)], [_assign(100_001, 5)]]
    # The new run already separates the two people: no cut needed.
    # DE: Der neue Lauf trennt die Personen schon: kein Schnitt nötig.
    apart = remap_edits(old, _table((3, 0, 49, 0.0), (4, 50, 99, 0.0)), log)
    assert apart == [[], [_assign(3, 4)], [_assign(4, 5)]]


def test_remap_merge() -> None:
    old = _table((1, 0, 40, 0.0), (2, 60, 99, 0.0))
    log = [_merge(1, 2), _assign(1, 7)]
    assert remap_edits(old, _table((5, 0, 40, 0.0), (6, 60, 99, 0.0)), log) == [
        [_merge(5, 6)],
        [_assign(5, 7)],
    ]
    # Found as one track now: nothing to merge, the number still arrives.
    # DE: Jetzt ein einziger Track: nichts zu verbinden, die Nummer kommt trotzdem an.
    assert remap_edits(old, _table((5, 0, 99, 0.0)), log) == [[], [_assign(5, 7)]]
