"""Tests for cv/track.py and cv/render.py (FakeDetector end-to-end — no GPU).

DE: Tests für cv/track.py und cv/render.py (FakeDetector end-to-end — ohne GPU).
"""

from __future__ import annotations

import pyarrow.parquet as pq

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
