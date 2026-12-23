"""One video out of many pieces of one or several videos (SPEC §5.12a).

Every piece is rendered like a normal export, but all with the same size, frame rate and
sound format, so the pieces can be joined without encoding a second time.
DE: Ein Video aus vielen Stücken eines oder mehrerer Videos. Jedes Stück wird wie ein Export
gerendert, alle mit gleicher Größe, Bildrate und gleichem Tonformat; so lassen sie sich ohne
zweites Kodieren zusammenfügen.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from volleytrack.cv import export_video
from volleytrack.cv.export_video import (
    BallPoint,
    ByFrame,
    ExportOptions,
    ExportResult,
    MapDot,
    OverlayBox,
    TrackStyle,
    output_size,
    render_export,
)
from volleytrack.cv.ingest import ffprobe, has_audio


@dataclass
class ReelClip:
    """One piece: where it comes from and what is drawn on it.

    ``load`` is called just before rendering, so only one piece is in memory.
    DE: Ein Stück: Herkunft und was gezeichnet wird. ``load`` läuft erst direkt vor dem
    Rendern, damit nur ein Stück im Speicher liegt.
    """

    src: Path
    options: ExportOptions
    audio_src: Path | None = None
    load: Callable[[], ClipOverlay] = field(default=lambda: ClipOverlay())

    @property
    def frames(self) -> int:
        assert self.options.frame_end is not None
        return self.options.frame_end - self.options.frame_start


@dataclass
class ClipOverlay:
    boxes: ByFrame[OverlayBox] = field(default_factory=dict)
    styles: dict[int, TrackStyle] = field(default_factory=dict)
    dots: ByFrame[MapDot] | None = None
    ball: dict[int, BallPoint] | None = None


def render_reel(
    clips: Sequence[ReelClip],
    dst: Path,
    *,
    progress_callback: Callable[[int, int], None] | None = None,
) -> ExportResult:
    """Render all clips and join them. The size and frame rate are those of the first one.

    DE: Alle Stücke rendern und zusammenfügen; Größe und Bildrate gibt das erste vor.
    """
    if not clips:
        raise ValueError("no clips")
    meta = ffprobe(clips[0].src)
    size = output_size(meta.width, meta.height, clips[0].options.resolution)
    folder = dst.with_suffix(".parts")
    best = export_video.available_encoder()
    try:
        # Pieces of different encoders cannot be joined: if the GPU encoder gives up on one
        # of them, all are made again on the CPU.
        # DE: Stücke verschiedener Encoder lassen sich nicht verbinden: gibt der GPU-Encoder
        # bei einem auf, entstehen alle neu auf der CPU.
        for encoder in dict.fromkeys((best, "libx264")):
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            try:
                frames = _render_parts(
                    clips, folder, size, meta.fps or 25.0, encoder, progress_callback
                )
                break
            except RuntimeError:
                if encoder == "libx264":
                    raise
        _join(folder, len(clips), dst)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return ExportResult(frames=frames, encoder=encoder, width=size[0], height=size[1])


def _render_parts(
    clips: Sequence[ReelClip],
    folder: Path,
    size: tuple[int, int],
    fps: float,
    encoder: str,
    progress_callback: Callable[[int, int], None] | None,
) -> int:
    width, height = size
    fit = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    )
    same_format = ["-vf", fit, "-r", f"{fps:.6f}", "-video_track_timescale", "90000"]
    same_format += ["-ar", "48000", "-ac", "2"]
    total, before = sum(clip.frames for clip in clips), 0
    for i, clip in enumerate(clips):

        def report(done: int, _total: int, before: int = before) -> None:
            if progress_callback is not None:
                progress_callback(before + done, total)

        overlay = clip.load()
        audio = clip.audio_src if clip.audio_src and has_audio(clip.audio_src) else None
        render_export(
            clip.src,
            folder / f"{i}.mp4",
            boxes_by_frame=overlay.boxes,
            styles=overlay.styles,
            dots_by_frame=overlay.dots,
            ball_by_frame=overlay.ball,
            options=replace(
                clip.options,
                minimap=clip.options.minimap and overlay.dots is not None,
                extra_ffmpeg_args=[*clip.options.extra_ffmpeg_args, *same_format],
                sound_always=True,
            ),
            audio_src=audio,
            encoder=encoder,
            progress_callback=report,
        )
        before += clip.frames
    return total


def _join(folder: Path, count: int, dst: Path) -> None:
    listing = folder / "list.txt"
    listing.write_text("".join(f"file '{i}.mp4'\n" for i in range(count)))
    proc = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-i", str(listing),
         "-c", "copy", "-movflags", "+faststart", str(dst)],
        capture_output=True,
    )  # fmt: skip
    if proc.returncode != 0:
        dst.unlink(missing_ok=True)
        raise RuntimeError(
            f"joining the clips failed: {proc.stderr.decode(errors='replace')[-500:]}"
        )
