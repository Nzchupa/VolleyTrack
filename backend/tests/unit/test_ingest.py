"""Tests for cv/ingest.py.

DE: Tests für cv/ingest.py.
"""

from __future__ import annotations

import pytest

from volleytrack.cv.ingest import extract_frame, extract_thumb, ffprobe, transcode_proxy


def test_ffprobe_reads_metadata(sample_video) -> None:
    meta = ffprobe(sample_video)
    assert meta.width == 320
    assert meta.height == 240
    assert meta.codec == "h264"
    assert meta.fps == pytest.approx(25.0)
    assert meta.duration_s == pytest.approx(1.0, abs=0.1)
    assert meta.rotation == 0


def test_transcode_proxy_produces_cfr_h264(sample_video, tmp_path) -> None:
    out = tmp_path / "proxy.mp4"
    transcode_proxy(sample_video, out)
    assert out.exists() and out.stat().st_size > 0
    meta = ffprobe(out)
    assert meta.codec == "h264"
    assert meta.fps == pytest.approx(25.0)


def test_extract_thumb_and_frame(sample_video, tmp_path) -> None:
    thumb = tmp_path / "thumb.jpg"
    extract_thumb(sample_video, thumb)
    assert thumb.exists() and thumb.stat().st_size > 0

    frame = tmp_path / "frame.jpg"
    extract_frame(sample_video, frame, frame_idx=10, fps=25.0)
    assert frame.exists() and frame.stat().st_size > 0
