"""Tests for cv/track.py and cv/render.py (FakeDetector end-to-end — no GPU).

DE: Tests für cv/track.py und cv/render.py (FakeDetector end-to-end — ohne GPU).
"""

from __future__ import annotations

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from volleytrack.cv.detect import _SCHEMA as _DET_SCHEMA
from volleytrack.cv.detect import FakeDetector, detect_video
from volleytrack.cv.render import debug_render
from volleytrack.cv.track import make_tracker, track_video


def test_track_video_assigns_stable_ids(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    detect_video(sample_video, detections_dir, FakeDetector())

    tracks_path = tmp_path / "tracks_raw.parquet"
    summary = track_video(detections_dir, tracks_path, frame_rate=25.0)

    assert summary.frames == 25
    # The first frames only confirm the track (MIN_CONFIRM_S) and carry no id yet.
    # DE: Die ersten Frames bestätigen den Track nur und tragen noch keine ID.
    assert summary.boxes == 25 - make_tracker(25.0).minimum_consecutive_frames
    assert summary.tracks == 1  # one fixed box per frame → a single track

    table = pq.read_table(tracks_path)
    assert table.column_names == [
        "frame_idx",
        "t_s",
        "track_no",
        "x1",
        "y1",
        "x2",
        "y2",
        "conf",
        "kp",
    ]
    track_nos = table.column("track_no").to_pylist()
    assert len(set(track_nos)) == 1  # stable ID across all frames
    # Keypoints travel with the matched detection through ByteTrack.
    # DE: Die Punkte wandern mit der zugeordneten Erkennung durch ByteTrack.
    assert all(kp is not None and len(kp) == 51 for kp in table.column("kp").to_pylist())


def test_debug_render_writes_mp4(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    detect_video(sample_video, detections_dir, FakeDetector())
    tracks_path = tmp_path / "tracks_raw.parquet"
    track_video(detections_dir, tracks_path, frame_rate=25.0)

    out = tmp_path / "annotated.mp4"
    debug_render(sample_video, tracks_path, out)
    assert out.exists() and out.stat().st_size > 0


def _write_parts(detections_dir, frames: int, people: int, junk: int) -> None:
    """Synthetic detections: ``people`` steady boxes plus ``junk`` low-confidence ones."""
    rows = []
    for f in range(frames):
        for p in range(people):
            x = 40.0 * p + f
            rows.append(
                {
                    "frame_idx": f,
                    "t_s": f / 25.0,
                    "x1": x,
                    "y1": 100.0,
                    "x2": x + 30.0,
                    "y2": 180.0,
                    "conf": 0.9,
                }
            )
        for k in range(junk):
            x = 40.0 * (people + k) + 5.0 * f
            rows.append(
                {
                    "frame_idx": f,
                    "t_s": f / 25.0,
                    "x1": x,
                    "y1": 400.0,
                    "x2": x + 30.0,
                    "y2": 480.0,
                    "conf": 0.05,
                }
            )
    detections_dir.mkdir(parents=True)
    pq.write_table(
        pa.Table.from_pylist(rows, schema=_DET_SCHEMA), detections_dir / "part-00000.parquet"
    )


def test_track_video_handles_unmatched_detections(tmp_path) -> None:
    # Regression: ByteTrack returns fewer boxes than it gets when some stay unmatched;
    # indexing tracker ids by input position raised "index 19 is out of bounds".
    # DE: Regression: ByteTrack liefert weniger Boxen zurück als eingegeben.
    detections_dir = tmp_path / "detections"
    _write_parts(detections_dir, frames=10, people=17, junk=3)
    tracks_path = tmp_path / "tracks_raw.parquet"

    summary = track_video(detections_dir, tracks_path, frame_rate=25.0)

    table = pq.read_table(tracks_path)
    assert summary.tracks == 17
    # Every row keeps the box of the detection that got the id: no junk boxes, and one
    # track id per person column.
    # DE: Jede Zeile behält die Box der Erkennung, die die ID bekam.
    rows = table.to_pylist()
    assert all(row["conf"] == pytest.approx(0.9) for row in rows)
    assert all(row["y1"] == pytest.approx(100.0) for row in rows)
    person_by_track: dict[int, set[int]] = {}
    for row in rows:
        person = round((row["x1"] - row["frame_idx"]) / 40.0)
        person_by_track.setdefault(row["track_no"], set()).add(person)
    assert all(len(people) == 1 for people in person_by_track.values())


def _write_rows(detections_dir, rows) -> None:
    detections_dir.mkdir(parents=True)
    pq.write_table(
        pa.Table.from_pylist(rows, schema=_DET_SCHEMA), detections_dir / "part-00000.parquet"
    )


def _box(f: int, x: float, conf: float = 0.9) -> dict:
    return {
        "frame_idx": f,
        "t_s": f / 30.0,
        "x1": x,
        "y1": 100.0,
        "x2": x + 30.0,
        "y2": 180.0,
        "conf": conf,
    }


def test_track_survives_missed_detections_and_weak_boxes(tmp_path) -> None:
    # A player seen only weakly for a while (conf 0.15, e.g. partly hidden at the net)
    # and then missed for 10 frames keeps one id: weak boxes hold the tracked state, empty
    # frames age it and the next strong box re-finds it.
    # DE: Ein zeitweise nur schwach erkannter, dann 10 Frames verpasster Spieler behält
    # eine ID: schwache Boxen halten den Track, der nächste starke findet ihn wieder.
    rows = [_box(f, 100.0 + 2 * f) for f in range(20)]
    rows += [_box(f, 100.0 + 2 * f, conf=0.15) for f in range(20, 40)]
    rows += [_box(f, 100.0 + 2 * f) for f in range(50, 60)]
    rows += [_box(f, 900.0) for f in range(30)]  # a second player keeps frames non-empty
    rows.sort(key=lambda r: r["frame_idx"])
    detections_dir = tmp_path / "detections"
    _write_rows(detections_dir, rows)

    tracks_path = tmp_path / "tracks_raw.parquet"
    track_video(detections_dir, tracks_path, frame_rate=30.0)

    moving = [r for r in pq.read_table(tracks_path).to_pylist() if r["x1"] < 800]
    assert {r["track_no"] for r in moving} == {moving[0]["track_no"]}
    frames = {r["frame_idx"] for r in moving}
    assert 39 in frames  # weak boxes were kept
    assert 59 in frames  # re-found after the gap


def test_track_ignores_single_frame_ghosts(tmp_path) -> None:
    rows = [_box(f, 100.0) for f in range(30)]
    rows.append(_box(10, 600.0))  # one-frame false positive
    rows.sort(key=lambda r: r["frame_idx"])
    detections_dir = tmp_path / "detections"
    _write_rows(detections_dir, rows)

    tracks_path = tmp_path / "tracks_raw.parquet"
    summary = track_video(detections_dir, tracks_path, frame_rate=30.0)

    assert summary.tracks == 1


def test_track_feeds_empty_frames_with_stride(tmp_path) -> None:
    # With stride 2 only even frames exist; frames 20..38 have no boxes at all and must
    # still be counted as processed (empty) frames.
    # DE: Bei Stride 2 zählen leere verarbeitete Frames trotzdem.
    rows = [_box(f, 100.0) for f in range(0, 20, 2)] + [_box(f, 100.0) for f in range(40, 60, 2)]
    detections_dir = tmp_path / "detections"
    _write_rows(detections_dir, rows)

    summary = track_video(detections_dir, tmp_path / "t.parquet", frame_rate=15.0, stride=2)

    assert summary.frames == 30
    assert summary.tracks == 1


def test_weak_but_steady_player_starts_a_track(tmp_path) -> None:
    # Far back row behind the net: seen in every frame, but only with conf 0.3.
    # DE: Hintere Reihe hinter dem Netz: in jedem Frame, aber nur mit conf 0.3.
    rows = [_box(f, 400.0, conf=0.3) for f in range(30)]
    detections_dir = tmp_path / "detections"
    _write_rows(detections_dir, rows)
    tracks_path = tmp_path / "tracks_raw.parquet"
    summary = track_video(detections_dir, tracks_path, frame_rate=30.0)
    assert summary.tracks == 1
