"""`vt` command (Typer) — CV pipeline from the CLI.

DE: `vt`-Kommando (Typer) — CV-Pipeline von der Kommandozeile.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from volleytrack.cv.detect import DEFAULT_PRESET, PRESETS, UltralyticsDetector, detect_video
from volleytrack.cv.ingest import ffprobe, transcode_proxy
from volleytrack.cv.render import debug_render as _render_tracks
from volleytrack.cv.track import track_video

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.command()
def ingest(
    src: Annotated[Path, typer.Argument(help="source video")],
    dst: Annotated[Path, typer.Argument(help="output proxy.mp4")],
    fps: Annotated[
        int | None, typer.Option(help="override proxy fps (default: source fps, ≤ 30)")
    ] = None,
) -> None:
    """Probe a video and transcode a constant-fps H.264 proxy (SPEC §5.1)."""
    meta = ffprobe(src)
    transcode_proxy(src, dst, fps=fps)
    typer.echo(f"proxy -> {dst} ({meta.width}x{meta.height}, {meta.fps:.2f} fps)")


@app.command()
def detect(
    src: Annotated[Path, typer.Argument(help="proxy video")],
    detections_dir: Annotated[Path, typer.Argument(help="output detections dir")],
    preset: Annotated[str, typer.Option(help="fast | balanced | accurate")] = DEFAULT_PRESET,
    batch_size: Annotated[int, typer.Option(help="frames per batch")] = 8,
) -> None:
    """Run person detection over a proxy video (needs the GPU)."""
    if preset not in PRESETS:
        raise typer.BadParameter(f"unknown preset {preset!r}; choose from {sorted(PRESETS)}")
    cfg = PRESETS[preset]
    detector = UltralyticsDetector(model_name=cfg.model, imgsz=cfg.imgsz)
    summary = detect_video(src, detections_dir, detector, stride=cfg.stride, batch_size=batch_size)
    typer.echo(
        f"{summary.frames_processed} frames, {summary.detections} detections, "
        f"{summary.processing_fps:.1f} fps"
    )


@app.command()
def track(
    detections_dir: Annotated[Path, typer.Argument(help="detections dir")],
    tracks_path: Annotated[Path, typer.Argument(help="output tracks_raw.parquet")],
    frame_rate: Annotated[float, typer.Option(help="proxy fps / stride")],
) -> None:
    """Run ByteTrack over detection parts → tracks_raw.parquet."""
    summary = track_video(detections_dir, tracks_path, frame_rate=frame_rate)
    typer.echo(
        f"{summary.tracks} tracks, {summary.frames} frames, {summary.boxes} boxes -> {tracks_path}"
    )


@app.command()
def debug_render(
    src: Annotated[Path, typer.Argument(help="proxy video")],
    tracks_path: Annotated[Path, typer.Argument(help="tracks_raw.parquet")],
    dst: Annotated[Path, typer.Argument(help="output annotated mp4")],
) -> None:
    """Dev-only: draw tracked boxes + IDs over a video."""
    out = _render_tracks(src, tracks_path, dst)
    typer.echo(f"rendered -> {out}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
