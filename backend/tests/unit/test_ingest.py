"""Tests for cv/ingest.py.

DE: Tests für cv/ingest.py.
"""

from __future__ import annotations

import subprocess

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


def _make_vfr(path) -> None:
    """Concatenate a 10 fps and a 30 fps segment into one variable-frame-rate file."""
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=160x120:rate=10:duration=1",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=160x120:rate=30:duration=1",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map",
            "[v]",
            "-c:v",
            "libx264",
            "-vsync",
            "vfr",
            "-movflags",
            "+faststart",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


def test_vfr_source_probes_and_transcodes_to_cfr(tmp_path) -> None:
    vfr = tmp_path / "vfr.mp4"
    _make_vfr(vfr)

    meta = ffprobe(vfr)
    assert meta.fps > 0
    assert meta.duration_s == pytest.approx(2.0, abs=0.3)

    proxy = tmp_path / "proxy.mp4"
    transcode_proxy(vfr, proxy)
    assert proxy.exists() and proxy.stat().st_size > 0
    proxy_meta = ffprobe(proxy)
    assert proxy_meta.fps == pytest.approx(round(meta.fps))


def test_transcode_reports_progress_and_leaves_nothing_when_stopped(sample_video, tmp_path) -> None:
    out = tmp_path / "out" / "proxy.mp4"
    seen: list[tuple[int, int]] = []
    transcode_proxy(sample_video, out, progress_callback=lambda *p: seen.append(p))
    assert seen and all(total == 1 for _, total in seen)

    before = out.read_bytes()

    def stop(_done: int, _total: int) -> None:
        raise InterruptedError

    with pytest.raises(InterruptedError):
        transcode_proxy(sample_video, out, progress_callback=stop)
    assert [p.name for p in out.parent.iterdir()] == ["proxy.mp4"]
    assert out.read_bytes() == before


def test_transcode_failure_says_why(tmp_path) -> None:
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"not a video")
    with pytest.raises(Exception, match="."):
        transcode_proxy(broken, tmp_path / "proxy.mp4")
    assert not (tmp_path / "proxy.mp4").exists()
