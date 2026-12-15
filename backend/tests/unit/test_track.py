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
from volleytrack.cv.track import track_video


def test_track_video_assigns_stable_ids(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    detect_video(sample_video, detections_dir, FakeDetector())

    tracks_path = tmp_path / "tracks_raw.parquet"
    summary = track_video(detections_dir, tracks_path, frame_rate=25.0)

    assert summary.frames == 25
    assert summary.boxes == 25
    assert summary.tracks == 1  # one fixed box per frame → a single track

    table = pq.read_table(tracks_path)
    assert table.column_names == ["frame_idx", "t_s", "track_no", "x1", "y1", "x2", "y2", "conf"]
    track_nos = table.column("track_no").to_pylist()
    assert len(set(track_nos)) == 1  # stable ID across all frames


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
