"""Tests for the `vt` CLI (Typer).

DE: Tests für das `vt`-CLI (Typer).
"""

from __future__ import annotations

import json

from typer.testing import CliRunner

from volleytrack.cv.cli import app
from volleytrack.cv.detect import FakeDetector, detect_video
from volleytrack.cv.track import track_video

runner = CliRunner()


def test_vt_help_lists_commands() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for command in (
        "ingest",
        "detect",
        "track",
        "debug-render",
        "calibrate",
        "postprocess",
        "stats",
    ):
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


def test_full_chain_produces_stats(long_sample_video, tmp_path) -> None:
    # FakeDetector → ByteTrack → tracks_raw. 2 s, because a track's first frames only
    # confirm it and a 1 s clip would fall under the 1 s minimum track duration.
    # DE: 2 s, weil die ersten Frames den Track nur bestätigen.
    detections_dir = tmp_path / "detections"
    detect_video(long_sample_video, detections_dir, FakeDetector())
    tracks_path = tmp_path / "tracks_raw.parquet"
    track_video(detections_dir, tracks_path, frame_rate=25.0)

    # Court fills the 320x240 frame.
    points_file = tmp_path / "points.json"
    points_file.write_text(
        json.dumps(
            {
                "corner_bl": [0, 240],
                "corner_br": [320, 240],
                "corner_tl": [0, 0],
                "corner_tr": [320, 0],
            }
        )
    )
    calibration_path = tmp_path / "calibration.json"
    result = runner.invoke(
        app,
        ["calibrate", str(points_file), str(calibration_path), "--width", "320", "--height", "240"],
    )
    assert result.exit_code == 0, result.output

    positions_path = tmp_path / "positions.parquet"
    result = runner.invoke(
        app,
        [
            "postprocess",
            str(tracks_path),
            str(calibration_path),
            str(positions_path),
            "--fps",
            "25",
        ],
    )
    assert result.exit_code == 0, result.output
    assert positions_path.exists()

    stats_path = tmp_path / "stats.json"
    result = runner.invoke(app, ["stats", str(positions_path), str(stats_path), "--fps", "25"])
    assert result.exit_code == 0, result.output
    data = json.loads(stats_path.read_text())
    assert "players" in data
    assert len(data["players"]) >= 1
