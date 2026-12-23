"""`vt` command (Typer) — CV pipeline from the CLI.

DE: `vt`-Kommando (Typer) — CV-Pipeline von der Kommandozeile.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated

import numpy as np
import typer

from volleytrack.cv import ball as ball_cv
from volleytrack.cv.detect import DEFAULT_PRESET, PRESETS, UltralyticsDetector, detect_video
from volleytrack.cv.edits import replay
from volleytrack.cv.geometry import (
    COURT_POINTS,
    CourtMap,
    fit_court,
    visible_polygon,
)
from volleytrack.cv.ingest import ffprobe, transcode_proxy
from volleytrack.cv.lens import Lens
from volleytrack.cv.postprocess import (
    apply_edits,
    compute_positions,
    filter_tracks,
    write_positions,
)
from volleytrack.cv.rallies import activity_signal, detect_rallies
from volleytrack.cv.render import debug_render as _render_tracks
from volleytrack.cv.rows import Rows
from volleytrack.cv.stats import compute_stats, heatmap, render_heatmap, serve_formation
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
    stride: Annotated[int, typer.Option(help="detection stride (preset)")] = 1,
) -> None:
    """Run ByteTrack over detection parts → tracks_raw.parquet."""
    summary = track_video(detections_dir, tracks_path, frame_rate=frame_rate, stride=stride)
    typer.echo(
        f"{summary.tracks} tracks, {summary.frames} frames, {summary.boxes} boxes -> {tracks_path}"
    )


@app.command()
def ball(
    src: Annotated[Path, typer.Argument(help="proxy video")],
    out_dir: Annotated[Path, typer.Argument(help="output dir (candidates + ball_track.parquet)")],
    preset: Annotated[str, typer.Option(help="fast | balanced | accurate")] = DEFAULT_PRESET,
    model: Annotated[str, typer.Option(help="own weights (.npz or .pt); empty = bundled")] = "",
    class_id: Annotated[int, typer.Option(help="ball class id in own weights")] = 0,
    imgsz: Annotated[int, typer.Option(help="inference size; 0 = preset")] = 0,
) -> None:
    """Find the ball (needs the GPU): raw candidates → smoothed ball_track.parquet."""
    if preset not in ball_cv.BALL_PRESETS:
        raise typer.BadParameter(f"unknown preset {preset!r}")
    cfg = ball_cv.BALL_PRESETS[preset]
    model = model or cfg.model
    detector = ball_cv.make_ball_detector(model, imgsz or cfg.imgsz, class_id)
    candidates_dir = out_dir / "ball_detections"
    summary = detect_video(
        src,
        candidates_dir,
        detector,
        batch_size=ball_cv.ball_batch_size(model),
        preset=f"ball-{preset}",
        model=model,
    )
    meta = ffprobe(src)
    track_rows = ball_cv.build_ball_track(
        ball_cv.read_candidates(candidates_dir),
        fps=meta.fps,
        width_px=float(meta.width),
        params=ball_cv.track_params(candidates_dir),
    )
    ball_cv.write_ball_track(track_rows, out_dir / "ball_track.parquet")
    seen = sum(1 for row in track_rows if not row["interpolated"])
    typer.echo(
        f"ball in {seen}/{summary.frames_done} frames, {len(track_rows)} with interpolation, "
        f"{summary.processing_fps:.1f} fps"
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


@app.command()
def calibrate(
    points_file: Annotated[Path, typer.Argument(help="JSON: {point_name: [x_px, y_px]}")],
    output: Annotated[Path, typer.Argument(help="output calibration.json")],
    width: Annotated[int, typer.Option(help="image width in px")],
    height: Annotated[int, typer.Option(help="image height in px")],
) -> None:
    """Estimate the homography from named court points and write calibration.json."""
    points = json.loads(points_file.read_text())
    names = list(points)
    image = np.float32([points[name] for name in names])
    court = np.float32([COURT_POINTS[name] for name in names])
    fit = fit_court(image, court, width=width, height=height)
    lens = fit.court.lens
    polygon = visible_polygon(fit.court, width, height).tolist()
    output.write_text(
        json.dumps(
            {
                "homography": fit.court.homography.tolist(),
                "lens_strength": lens.strength if lens else None,
                "reprojection_error_px": fit.error_px,
                "visible_polygon": polygon,
                "width": width,
                "height": height,
            }
        )
    )
    floor = "unknown with 4 points" if fit.error_m is None else f"{100 * fit.error_m:.0f} cm"
    typer.echo(
        f"calibration -> {output} (reprojection error {fit.error_px:.2f} px, on the floor {floor})"
    )


@app.command()
def postprocess(
    tracks_path: Annotated[Path, typer.Argument(help="tracks_raw.parquet")],
    calibration_path: Annotated[Path, typer.Argument(help="calibration.json")],
    positions_path: Annotated[Path, typer.Argument(help="output positions.parquet")],
    fps: Annotated[float, typer.Option(help="proxy fps")],
    edits_path: Annotated[Path | None, typer.Option(help="optional edits.json")] = None,
) -> None:
    """Filter tracks, apply edits and compute positions → positions.parquet (SPEC §5.7)."""
    calibration = json.loads(calibration_path.read_text())
    strength = calibration.get("lens_strength")
    homography = CourtMap(
        np.array(calibration["homography"]),
        None if strength is None else Lens(strength, calibration["width"], calibration["height"]),
    )
    polygon = np.array(calibration["visible_polygon"], dtype=np.float32)

    rows = Rows.read(tracks_path)
    edits = json.loads(edits_path.read_text()) if edits_path else []
    state = replay(edits)
    filtered = filter_tracks(
        state.renumbered(rows), homography=homography, fps=fps, force_keep=state.kept
    )
    edited = apply_edits(filtered.kept_rows, edits)
    positions = compute_positions(edited, homography=homography, visible_polygon=polygon, fps=fps)
    write_positions(positions, positions_path)
    typer.echo(
        f"positions -> {positions_path} ({len(positions)} rows, "
        f"{len(filtered.hidden_track_nos)} hidden tracks)"
    )


@app.command()
def stats(
    positions_path: Annotated[Path, typer.Argument(help="positions.parquet")],
    output: Annotated[Path, typer.Argument(help="output stats.json")],
    fps: Annotated[float, typer.Option(help="proxy fps")],
    heatmap_dir: Annotated[
        Path | None, typer.Option(help="render one heatmap PNG per player")
    ] = None,
) -> None:
    """Compute player stats, rallies and serve formation → stats.json (SPEC §5.9)."""
    positions = Rows.read(positions_path)
    rallies = detect_rallies(activity_signal(positions, fps=fps), fps=fps)
    result = compute_stats(positions, fps=fps)
    result["rallies"] = [{"frame_start": r.frame_start, "frame_end": r.frame_end} for r in rallies]
    result["serve_formation"] = serve_formation(positions, rallies, fps=fps)

    if heatmap_dir:
        for track_id, track_positions in positions.groups("track_id").items():
            render_heatmap(heatmap(track_positions), heatmap_dir / f"{track_id}.png")

    output.write_text(json.dumps(result, indent=2, default=str))
    typer.echo(f"stats -> {output}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
