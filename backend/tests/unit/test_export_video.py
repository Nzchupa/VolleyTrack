"""Tests for the rendered MP4 export (synthetic video, libx264 — no GPU).

DE: Tests für den gerenderten MP4-Export (synthetisches Video, libx264, ohne GPU).
"""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from volleytrack.cv import export_video
from volleytrack.cv.export_video import (
    ExportCancelled,
    ExportOptions,
    MapDot,
    OverlayBox,
    TrackStyle,
    draw_overlay,
    held_at,
    hex_to_bgr,
    output_size,
    render_export,
)
from volleytrack.cv.ingest import ffprobe


def _frame_count(path) -> int:
    cap = cv2.VideoCapture(str(path))
    count = 0
    while cap.read()[0]:
        count += 1
    cap.release()
    return count


def test_hex_to_bgr_and_fallback() -> None:
    assert hex_to_bgr("#FF0000") == (0, 0, 255)
    assert hex_to_bgr("") == hex_to_bgr("#22C55E")
    assert hex_to_bgr("#zzzzzz") == hex_to_bgr("#22C55E")


def test_output_size_is_even_and_never_upscaled() -> None:
    assert output_size(1920, 1080, "source") == (1920, 1080)
    assert output_size(1920, 1080, "720") == (1280, 720)
    assert output_size(320, 240, "720") == (320, 240)
    w, h = output_size(1918, 1078, "480")
    assert h == 480 and w % 2 == 0


def test_held_at_keeps_last_frame_briefly() -> None:
    data = {10: ["a"]}
    assert held_at(data, 10) == ["a"]
    assert held_at(data, 12) == ["a"]
    assert held_at(data, 13) == []


def test_options_reject_bad_values() -> None:
    with pytest.raises(ValueError):
        ExportOptions(overlay="sparkles")
    with pytest.raises(ValueError):
        ExportOptions(frame_start=10, frame_end=10)


def test_draw_overlay_uses_team_colour_and_skeleton() -> None:
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    kp = [-1] * 34
    # Left shoulder (5) → left elbow (7): one visible bone.
    kp[10:12] = [200, 50]
    kp[14:16] = [200, 150]
    boxes = [OverlayBox(1, 20, 40, 80, 200, keypoints=kp)]
    draw_overlay(
        frame,
        boxes,
        {1: TrackStyle("7", "#FF0000")},
        mode="both",
        labels=True,
        scale=1.0,
    )
    # Box edge and skeleton bone in red (BGR), allowing for anti-aliasing.
    # DE: Boxkante und Knochen in Rot (BGR), Kantenglättung berücksichtigt.
    edge = frame[120, 19:22]
    bone = frame[100, 199:202]
    for pixels in (edge, bone):
        assert pixels[:, 2].max() > 200 and pixels[:, 1].max() < 60
    assert frame[25:40, 20:40].any()  # label tag above the box


def test_render_export_range_resolution_and_minimap(tmp_path, long_sample_video) -> None:
    dst = tmp_path / "out.mp4"
    boxes = {f: [OverlayBox(1, 10, 10, 60, 120)] for f in range(0, 50, 2)}
    dots = {f: [MapDot(4.5, 3.0, "A1", "#3B82F6")] for f in range(50)}
    progress: list[tuple[int, int]] = []
    result = render_export(
        long_sample_video,
        dst,
        boxes_by_frame=boxes,
        styles={1: TrackStyle("A1")},
        dots_by_frame=dots,
        options=ExportOptions(
            overlay="boxes", minimap=True, resolution="source", frame_start=10, frame_end=35
        ),
        encoder="libx264",
        progress_callback=lambda done, total: progress.append((done, total)),
    )
    assert result.frames == 25
    assert (result.width, result.height) == (320, 240)
    assert progress[-1] == (25, 25)
    meta = ffprobe(dst)
    assert meta.codec == "h264"
    assert abs(meta.duration_s - 1.0) < 0.15
    assert _frame_count(dst) == 25


def test_render_export_cancel_removes_partial_file(tmp_path, long_sample_video) -> None:
    dst = tmp_path / "out.mp4"

    def cancel(done: int, _total: int) -> None:
        if done >= 25:
            raise ExportCancelled

    with pytest.raises(ExportCancelled):
        render_export(
            long_sample_video,
            dst,
            boxes_by_frame={},
            styles={},
            options=ExportOptions(),
            encoder="libx264",
            progress_callback=cancel,
        )
    assert not dst.exists()


def test_failed_nvenc_falls_back_to_libx264(tmp_path, sample_video, monkeypatch) -> None:
    monkeypatch.setattr(export_video, "available_encoder", lambda: "h264_nvenc")
    real_args = export_video._encoder_args

    def broken_nvenc(encoder: str) -> list[str]:
        if encoder == "h264_nvenc":
            return ["-c:v", "no_such_encoder"]
        return real_args(encoder)

    monkeypatch.setattr(export_video, "_encoder_args", broken_nvenc)
    result = render_export(
        sample_video,
        tmp_path / "out.mp4",
        boxes_by_frame={},
        styles={},
        options=ExportOptions(resolution="source"),
    )
    assert result.encoder == "libx264"
    assert (tmp_path / "out.mp4").exists()


def test_draw_ball_marker_and_trail() -> None:
    from volleytrack.cv.export_video import BallPoint, draw_ball

    frame = np.zeros((720, 1280, 3), dtype=np.uint8)
    ball = {f: BallPoint(x=100.0 + 10 * f, y=300.0) for f in range(5)}
    draw_ball(frame, ball, 4, scale=1.0)
    b, g, r = frame[300, 140]
    assert r > 200 and g > 150 and b < 100  # yellow marker at the current position
    assert frame[300, 110].any()  # trail behind it
    empty = np.zeros_like(frame)
    draw_ball(empty, ball, 10, scale=1.0)
    assert not empty.any()  # no ball on this frame → nothing drawn


@pytest.mark.parametrize("sound_s", [None, 0.5, 5.0], ids=["silent", "short", "long"])
def test_export_is_as_long_as_the_video(tmp_path, long_sample_video, sound_s) -> None:
    # Regression: the export ended where a shorter sound track ended.
    # DE: Regression: der Export endete dort, wo eine kürzere Tonspur endete.
    import subprocess

    original = long_sample_video
    if sound_s is not None:
        original = tmp_path / "original.mp4"
        sine = ["-f", "lavfi", "-i", f"sine=frequency=440:duration={sound_s}"]
        cmd = ["ffmpeg", "-y", "-i", str(long_sample_video), *sine, "-c:v", "copy"]
        subprocess.run([*cmd, "-c:a", "aac", str(original)], check=True, capture_output=True)
    dst = tmp_path / "out.mp4"
    result = render_export(
        long_sample_video,
        dst,
        boxes_by_frame={},
        styles={},
        options=ExportOptions(),
        audio_src=original,
        encoder="libx264",
    )
    assert result.frames == _frame_count(dst) == 50
    assert abs(ffprobe(dst).duration_s - 2.0) < 0.1


def test_export_of_a_cut_off_video_fails(tmp_path, long_sample_video, monkeypatch) -> None:
    # Wrapped, not subclassed: a Python subclass of an OpenCV type crashes when freed.
    # DE: Umhüllt statt abgeleitet: eine Unterklasse eines OpenCV-Typs stürzt beim Freigeben ab.
    real = export_video.cv2.VideoCapture

    class Announces:
        def __init__(self, path: str) -> None:
            self.video = real(path)

        def get(self, prop: int) -> float:
            announced = prop == export_video.cv2.CAP_PROP_FRAME_COUNT
            return 500.0 if announced else self.video.get(prop)

        def __getattr__(self, name: str):
            return getattr(self.video, name)

    monkeypatch.setattr(export_video.cv2, "VideoCapture", Announces)
    with pytest.raises(RuntimeError, match="frame 50 of 500"):
        render_export(
            long_sample_video,
            tmp_path / "out.mp4",
            boxes_by_frame={},
            styles={},
            options=ExportOptions(),
            encoder="libx264",
        )
    assert not (tmp_path / "out.mp4").exists()


def test_overlay_blocks_are_loaded_once_and_dropped() -> None:
    from volleytrack.services.video_export import BLOCK_FRAMES, FrameBlocks

    loaded: list[int] = []

    def load(first: int, stop: int) -> dict[int, list[int]]:
        loaded.append(first // BLOCK_FRAMES)
        return {frame: [frame] for frame in range(first, stop)}

    blocks = FrameBlocks(load)
    for frame in range(3 * BLOCK_FRAMES):
        assert export_video.held_at(blocks, frame) == [frame]
    assert loaded == [0, 1, 2]
    assert sorted(blocks._blocks) == [1, 2]
