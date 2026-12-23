"""Video ingest: ffprobe metadata, proxy transcode, thumb and frame extraction.

Pure module — subprocess ffmpeg/ffprobe only, no DB/API imports (CLAUDE.md §5.5).
DE: Reines Modul — nur ffmpeg/ffprobe per Subprozess, keine DB-/API-Importe.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VideoMetadata:
    """Metadata read from a video file.

    DE: Metadaten einer Videodatei.
    """

    duration_s: float
    fps: float  # average source frame rate
    width: int
    height: int
    codec: str
    rotation: int  # degrees, 0/90/180/270


def _parse_fps(rate: str | None) -> float:
    """Parse an ffprobe frame-rate string like ``25/1`` or ``30000/1001``."""
    if not rate:
        return 0.0
    if "/" not in rate:
        return float(rate)
    num, den = rate.split("/", 1)
    try:
        denominator = int(den)
    except ValueError:
        return 0.0
    return float(num) / denominator if denominator else 0.0


def _parse_rotation(video: dict) -> int:
    """Extract rotation degrees from the stream's tags or display-matrix side data."""
    for key in ("rotate", "rotation"):
        raw = video.get("tags", {}).get(key)
        if raw is not None:
            try:
                return int(float(raw))
            except (TypeError, ValueError):
                pass
    for side_data in video.get("side_data_list", []):
        if "rotation" in side_data:
            try:
                return int(float(side_data["rotation"]))
            except (TypeError, ValueError):
                pass
    return 0


def has_audio(path: Path) -> bool:
    """True if the file has a sound track (DE: True, wenn die Datei eine Tonspur hat)."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
         "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
    )  # fmt: skip
    return bool(proc.stdout.strip())


def ffprobe(path: Path) -> VideoMetadata:
    """Read video metadata with ffprobe.

    DE: Videometadaten mit ffprobe lesen.
    """
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            "-show_format",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    data = json.loads(proc.stdout)
    video_streams = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    if not video_streams:
        raise ValueError(f"no video stream found in {path}")
    video = video_streams[0]
    fmt = data.get("format", {})

    duration_s = float(fmt.get("duration") or video.get("duration") or 0.0)
    fps = _parse_fps(video.get("avg_frame_rate") or video.get("r_frame_rate"))
    return VideoMetadata(
        duration_s=duration_s,
        fps=fps,
        width=int(video["width"]),
        height=int(video["height"]),
        codec=video.get("codec_name", ""),
        rotation=_parse_rotation(video),
    )


def run_ffmpeg(
    cmd: list[str], *, duration_s: float, progress_callback: Callable[[int, int], None] | None
) -> None:
    """Run ffmpeg and report ``(seconds done, seconds in total)`` while it works.

    The callback may raise to stop. Messages go to a file: a pipe nobody empties fills up
    and ffmpeg then waits forever.
    DE: ffmpeg ausführen und den Fortschritt melden. Der Callback darf zum Abbrechen eine
    Ausnahme werfen. Meldungen gehen in eine Datei: eine volle Pipe hielte ffmpeg an.
    """
    with tempfile.TemporaryFile() as log:
        cmd = [cmd[0], "-nostats", "-loglevel", "error", "-progress", "pipe:1", *cmd[1:]]
        with subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, text=True
        ) as proc:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    key, _, value = line.strip().partition("=")
                    if key == "out_time_us" and value.isdigit() and progress_callback is not None:
                        progress_callback(int(value) // 1_000_000, max(1, round(duration_s)))
            except BaseException:
                proc.kill()
                raise
        if proc.returncode != 0:
            log.seek(0)
            message = log.read().decode(errors="replace").strip()
            raise RuntimeError(f"ffmpeg failed ({proc.returncode}): {message[-500:]}")


def transcode_proxy(
    src: Path,
    dst: Path,
    *,
    fps: int | None = None,
    max_width: int = 1920,
    progress_callback: Callable[[int, int], None] | None = None,
) -> None:
    """Transcode to a constant-fps H.264 proxy (SPEC §5.1).

    Rounds the source fps up to a max of 30, caps width at ``max_width`` (aspect kept),
    drops audio, applies rotation (ffmpeg auto-rotates by default) and adds ``+faststart``.
    ``dst`` appears only when complete.
    DE: In einen CFR-H.264-Proxy umwandeln (SPEC §5.1). ``dst`` erscheint erst fertig.
    """
    meta = ffprobe(src)
    proxy_fps = fps if fps is not None else min(30, max(1, round(meta.fps) or 25))
    dst.parent.mkdir(parents=True, exist_ok=True)
    part = dst.with_name(f"{dst.stem}.part{dst.suffix}")
    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(src),
        "-vf",
        f"scale='min({max_width},iw)':-2",
        "-r",
        str(proxy_fps),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-an",
        "-movflags",
        "+faststart",
        str(part),
    ]
    try:
        run_ffmpeg(cmd, duration_s=meta.duration_s, progress_callback=progress_callback)
        part.replace(dst)
    finally:
        part.unlink(missing_ok=True)


def extract_thumb(src: Path, dst: Path, *, at_ratio: float = 0.1) -> None:
    """Extract a JPEG thumbnail at ``at_ratio`` into the video.

    DE: Ein JPEG-Vorschaubild bei ``at_ratio`` der Videolänge extrahieren.
    """
    meta = ffprobe(src)
    t = max(0.0, meta.duration_s * at_ratio)
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-ss", str(t), "-i", str(src), "-frames:v", "1", "-q:v", "2", str(dst)],
        check=True,
        capture_output=True,
    )


def extract_frame(src: Path, dst: Path, *, frame_idx: int, fps: float) -> None:
    """Extract a single JPEG frame by proxy frame index (constant-fps proxy).

    DE: Ein einzelnes JPEG per Proxy-Frame-Index extrahieren (CFR-Proxy).

    A frame past the end leaves no file and raises ``IndexError``.
    DE: Hinter dem Ende entsteht keine Datei: ``IndexError``.
    """
    # Half a frame early: rounding ``idx / fps`` up would skip to the next frame.
    # DE: Ein halbes Bild früher: Aufrunden würde sonst das nächste Bild liefern.
    t = max(0.0, (frame_idx - 0.5) / fps) if fps > 0 else 0.0
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.unlink(missing_ok=True)
    result = subprocess.run(
        ["ffmpeg", "-y", "-ss", f"{t:.6f}", "-i", str(src), "-frames:v", "1", "-q:v", "2"]
        + [str(dst)],
        capture_output=True,
    )
    if not dst.exists() or dst.stat().st_size == 0:
        # Newer ffmpeg versions report the empty output as an error, older ones do not.
        # DE: Neuere ffmpeg-Versionen melden die leere Ausgabe als Fehler, ältere nicht.
        raise IndexError(f"no frame {frame_idx} in {src.name}")
    result.check_returncode()
