"""Tests for the `vt` CLI (Typer).

DE: Tests für das `vt`-CLI (Typer).
"""

from __future__ import annotations

from typer.testing import CliRunner

from volleytrack.cv.cli import app
from volleytrack.cv.detect import FakeDetector, detect_video

runner = CliRunner()


def test_vt_help_lists_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in ("ingest", "detect", "track", "debug-render"):
        assert command in result.output


def test_vt_ingest(sample_video, tmp_path) -> None:
    out = tmp_path / "proxy.mp4"
    result = runner.invoke(app, ["ingest", str(sample_video), str(out)])
    assert result.exit_code == 0, result.output
    assert out.exists()


def test_vt_track(sample_video, tmp_path) -> None:
    detections_dir = tmp_path / "detections"
    detect_video(sample_video, detections_dir, FakeDetector())
    tracks_path = tmp_path / "tracks_raw.parquet"

    result = runner.invoke(
        app, ["track", str(detections_dir), str(tracks_path), "--frame-rate", "25"]
    )
    assert result.exit_code == 0, result.output
    assert tracks_path.exists()
