"""Tests for cv/postprocess.py (filtering + edits).

DE: Tests für cv/postprocess.py (Filterung + Edits).
"""

from __future__ import annotations

import numpy as np
import pytest

from volleytrack.cv.postprocess import apply_edits, fill_box_gaps, filter_tracks, in_play_area


def _row(track_no: int, frame_idx: int, x1: float, y1: float, x2: float, y2: float) -> dict:
    return {
        "frame_idx": frame_idx,
        "t_s": frame_idx / 25.0,
        "track_no": track_no,
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
        "conf": 0.9,
    }


def test_apply_edits_merge() -> None:
    rows = [_row(1, i, 10, 10, 50, 100) for i in range(10)] + [
        _row(2, i, 60, 10, 100, 100) for i in range(10, 20)
    ]
    edited = apply_edits(rows, [{"op": "merge", "track_nos": [1, 2]}])
    assert len(edited) == 20
    assert {row["track_id"] for row in edited} == {"1"}
    assert {row["track_no"] for row in edited} == {1}
    assert rows[10]["track_no"] == 2  # the raw rows stay as they are


def test_apply_edits_split() -> None:
    rows = [_row(1, i, 10, 10, 50, 100) for i in range(10)]
    edit = {"op": "split", "track_no": 1, "frame_idx": 5, "new_track_no": 100_001}
    edited = apply_edits(rows, [edit])
    assert [r["track_id"] for r in edited] == ["1"] * 5 + ["100001"] * 5


def test_filter_keeps_tracks_the_owner_touched() -> None:
    # Far outside the play area and too short, but restored by the owner.
    # DE: Weit außerhalb und zu kurz, aber vom Besitzer wiederhergestellt.
    rows = [_row(1, i, 25, 5, 35, 10) for i in range(5)]
    result = filter_tracks(rows, homography=np.eye(3), fps=25.0, force_keep={1})
    assert len(result.kept_rows) == 5


def test_apply_edits_delete_and_restore() -> None:
    rows = [_row(1, i, 10, 10, 50, 100) for i in range(10)]
    assert len(apply_edits(rows, [{"op": "delete", "track_no": 1}])) == 0
    assert (
        len(apply_edits(rows, [{"op": "delete", "track_no": 1}, {"op": "restore", "track_no": 1}]))
        == 10
    )


def test_filter_tracks_drops_out_of_play() -> None:
    # identity homography → foot points in "pixels" are treated as metres; the box
    # bottom-centre at (30, 10) is far outside the play area.
    rows = [_row(1, i, 25, 5, 35, 10) for i in range(30)]
    result = filter_tracks(rows, homography=np.eye(3), fps=25.0)
    assert len(result.kept_rows) == 0


def test_in_play_area_boundaries() -> None:
    assert in_play_area(4.5, 9.0)
    assert not in_play_area(-2.0, 9.0)
    assert not in_play_area(12.0, 9.0)


def test_filter_tracks_duration_uses_time_span_with_stride() -> None:
    # Stride 2: 1.2 s of play = 15 rows at 25 fps. Row count would say 0.6 s.
    # DE: Stride 2: 1,2 s Spiel = 15 Zeilen; die Zeilenzahl ergäbe 0,6 s.
    h = np.diag([0.01, 0.01, 1.0])  # 100 px = 1 m, foot points inside the court
    long_rows = [_row(1, i, 300, 300, 400, 900) for i in range(0, 30, 2)]
    short_rows = [_row(2, i, 300, 300, 400, 900) for i in range(0, 20, 2)]
    result = filter_tracks(long_rows + short_rows, homography=h, fps=25.0)
    assert {row["track_no"] for row in result.kept_rows} == {1}


def test_fill_box_gaps_interpolates_short_gaps_only() -> None:
    def row(f: int, x: float, track_no: int = 1) -> dict:
        return {
            "frame_idx": f,
            "t_s": f / 30.0,
            "track_no": track_no,
            "x1": x,
            "y1": 0.0,
            "x2": x + 10.0,
            "y2": 20.0,
            "conf": 0.9,
        }

    raw = [row(0, 0.0), row(4, 40.0), row(100, 50.0), row(0, 500.0, track_no=2)]
    snapshot = [dict(r) for r in raw]

    out = fill_box_gaps(raw, max_gap_frames=5)

    assert raw == snapshot  # raw rows untouched
    track1 = sorted((r for r in out if r["track_no"] == 1), key=lambda r: r["frame_idx"])
    assert [r["frame_idx"] for r in track1] == [0, 1, 2, 3, 4, 100]  # 95-frame gap stays
    assert [r["interpolated"] for r in track1] == [False, True, True, True, False, False]
    assert track1[2]["x1"] == pytest.approx(20.0)
    assert track1[2]["t_s"] == pytest.approx(2 / 30.0)
    assert [r["frame_idx"] for r in out if r["track_no"] == 2] == [0]


def test_fill_box_gaps_interpolates_keypoints() -> None:
    kp_a = [0.0, 0.0, 0.9] * 17
    kp_b = [10.0, 20.0, 0.2] * 17

    def row(f: int, kp) -> dict:
        return {
            "frame_idx": f,
            "t_s": f / 30.0,
            "track_no": 1,
            "x1": 0.0,
            "y1": 0.0,
            "x2": 1.0,
            "y2": 1.0,
            "conf": 0.9,
            "kp": kp,
        }

    out = fill_box_gaps([row(0, kp_a), row(2, kp_b)], max_gap_frames=5)
    mid = next(r for r in out if r["frame_idx"] == 1)
    assert mid["kp"][:3] == pytest.approx([5.0, 10.0, 0.2])  # conf = min of both ends
    out = fill_box_gaps([row(0, kp_a), row(2, None)], max_gap_frames=5)
    assert next(r for r in out if r["frame_idx"] == 1)["kp"] is None


def _seated_kp(x: float) -> list[float]:
    """Flat COCO-17 keypoints of a person sitting: knees at hip height, ankles at y = 7.

    Identity homography, so the ankles (foot point) land on the court at (x, 7).
    DE: Sitzende Person: Knie auf Hüfthöhe, Knöchel bei y = 7.
    """
    head = [(x, -60.0)] * 5
    shoulders = [(x - 1, -50.0), (x + 1, -50.0)]
    arms = [(x, -35.0)] * 4
    hips = [(x - 1, -20.0), (x + 1, -20.0)]
    knees = [(x - 1, -17.0), (x + 1, -17.0)]
    ankles = [(x - 1, 7.0), (x + 1, 7.0)]
    pts = head + shoulders + arms + hips + knees + ankles
    return [v for px, py in pts for v in (px, py, 0.9)]


def test_play_area_is_tight_at_the_sides() -> None:
    # Bench along a side wall, 1.5 m from the sideline, is outside; a server 3 m behind
    # the end line is inside.
    assert not in_play_area(10.5, 4.0)
    assert in_play_area(4.5, -3.0)


def test_filter_tracks_drops_seated_people() -> None:
    standing = [_row(1, i, 3, 0, 5, 4) for i in range(30)]
    seated = [{**_row(2, i, 5, 0, 7, 7), "kp": _seated_kp(6.0)} for i in range(30)]
    result = filter_tracks(standing + seated, homography=np.eye(3), fps=25.0)
    assert {r["track_no"] for r in result.kept_rows} == {1}
    assert result.seated_track_nos == [2]


def test_fill_identity_gaps_bridges_one_slot_and_keeps_others() -> None:
    from volleytrack.cv.postprocess import fill_identity_gaps

    def rows(track_id: str, frames, x0: float) -> list[dict]:
        return [
            {
                "frame_idx": f,
                "t_s": f / 10.0,
                "track_id": track_id,
                "x_m": x0 + 0.1 * f,
                "y_m": 4.0,
                "speed_mps": 1.0,
                "visible": True,
                "interpolated": False,
                "estimated": False,
            }
            for f in frames
        ]

    positions = rows("1", range(0, 10), 1.0) + rows("5", range(30, 40), 1.0)
    positions += rows("2", range(0, 10), 5.0) + rows("6", range(80, 90), 5.0)  # gap 7 s
    polygon = np.array([[0, 0], [9, 0], [9, 18], [0, 18]], dtype=np.float32)
    group = {"1": "slot:A1", "5": "slot:A1", "2": "slot:A2", "6": "slot:A2"}
    est = fill_identity_gaps(positions, group, fps=10.0, visible_polygon=polygon, max_gap_s=4.0)
    assert sorted(e["frame_idx"] for e in est) == list(range(10, 30))
    assert all(e["estimated"] and e["track_id"] == "1" for e in est)
    # Constant 1 m/s on both sides → the bridge continues the straight line.
    # DE: Konstant 1 m/s auf beiden Seiten → die Brücke setzt die Gerade fort.
    for e in est:
        assert abs(e["x_m"] - (1.0 + 0.1 * e["frame_idx"])) < 0.05
        assert abs(e["speed_mps"] - 1.0) < 0.1
