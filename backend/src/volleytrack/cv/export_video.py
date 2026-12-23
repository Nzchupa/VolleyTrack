"""Rendered MP4 export: the browser overlay burned into the video with ffmpeg (SPEC §5.12).

Pure module (CLAUDE.md §5.5): takes paths, per-frame overlay data and options, writes an
MP4. Frames are read sequentially from the proxy (one seek to the start, never per frame),
drawn with OpenCV and piped as raw BGR into ffmpeg, which encodes with NVENC when it works
and falls back to libx264 otherwise.
DE: Gerendeter MP4-Export: das Browser-Overlay mit ffmpeg ins Video gebrannt. Reines
Modul; Frames werden sequenziell gelesen, mit OpenCV gezeichnet und roh an ffmpeg
übergeben (NVENC, falls es funktioniert, sonst libx264).
"""

from __future__ import annotations

import functools
import logging
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import cv2
import numpy as np

from volleytrack.cv.caption import caption_panel, stamp

logger = logging.getLogger("volleytrack.cv.export")

OVERLAY_MODES = ("boxes", "skeletons", "both", "none")
# Output heights; "source" keeps the proxy size (≤ 1920 px wide).
# DE: Ausgabehöhen; "source" behält die Proxy-Größe.
RESOLUTIONS = {"source": None, "720": 720, "480": 480}

# A frame without boxes shows the previous frame's boxes for this many frames, like the
# browser player (frontend overlayFrames.ts HOLD_FRAMES), so stride-2 tracks do not blink.
# DE: Wie im Browser-Player: fehlende Frames zeigen die Boxen des vorherigen Frames.
HOLD_FRAMES = 2

# COCO-17 bones, same pairs as the browser overlay.
# DE: COCO-17-Knochen, dieselben Paare wie im Browser-Overlay.
SKELETON_EDGES: tuple[tuple[int, int], ...] = (
    (5, 6), (5, 7), (7, 9), (6, 8), (8, 10),
    (5, 11), (6, 12), (11, 12),
    (11, 13), (13, 15), (12, 14), (14, 16),
    (0, 1), (0, 2), (1, 3), (2, 4),
)  # fmt: skip

COURT_LINES_M: tuple[tuple[float, float, float, float], ...] = (
    (0, 0, 9, 0),
    (0, 18, 9, 18),
    (0, 0, 0, 18),
    (9, 0, 9, 18),
    (0, 9, 9, 9),
    (0, 6, 9, 6),
    (0, 12, 9, 12),
)
DEFAULT_COLOR = "#22C55E"
# Same as the --ball token in the browser (yellow, readable on any picture).
# DE: Wie das --ball-Token im Browser (gelb, auf jedem Bild lesbar).
BALL_COLOR = "#FACC15"
# Frames of trail behind the ball, as in the player (~0.3 s at 30 fps).
# DE: Frames Spur hinter dem Ball, wie im Player.
BALL_TRAIL_FRAMES = 10


MISSING_FRAMES_OK = 5


class ExportCancelled(Exception):
    """Raised by the progress callback to stop the render; the partial file is removed."""


@dataclass(frozen=True)
class OverlayBox:
    """One player box on one frame, in proxy pixels.

    DE: Eine Spielerbox in einem Frame, in Proxy-Pixeln.
    """

    track_no: int
    x1: float
    y1: float
    x2: float
    y2: float
    interpolated: bool = False
    # 34 ints [x0, y0, …], -1 = not visible (cv.keypoints.compact), or None.
    keypoints: list[int] | None = None


@dataclass(frozen=True)
class TrackStyle:
    """Label and colour of a track (number → slot → #raw, team colour)."""

    label: str
    color: str = DEFAULT_COLOR


@dataclass(frozen=True)
class MapDot:
    """One player on the mini court map, in court metres."""

    x_m: float
    y_m: float
    label: str
    color: str = DEFAULT_COLOR


@dataclass
class ExportOptions:
    """What to draw and which part of the video to render.

    DE: Was gezeichnet wird und welcher Teil des Videos gerendert wird.
    """

    overlay: str = "boxes"
    labels: bool = True
    minimap: bool = False
    ball: bool = True
    resolution: str = "source"
    frame_start: int = 0
    # Exclusive; None = until the end of the video.
    # DE: Exklusiv; None = bis zum Videoende.
    frame_end: int | None = None
    # Heading and texts shown in the lower left corner (DE: Überschrift und Texte unten links).
    caption: list[str] = field(default_factory=list)
    # A silent track when there is no sound (DE: eine stille Tonspur, wenn der Ton fehlt).
    sound_always: bool = False
    extra_ffmpeg_args: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.overlay not in OVERLAY_MODES:
            raise ValueError(f"unknown overlay mode: {self.overlay}")
        if self.resolution not in RESOLUTIONS:
            raise ValueError(f"unknown resolution: {self.resolution}")
        if self.frame_start < 0 or (
            self.frame_end is not None and self.frame_end <= self.frame_start
        ):
            raise ValueError("empty frame range")


@dataclass(frozen=True)
class ExportResult:
    frames: int
    encoder: str
    width: int
    height: int


def hex_to_bgr(color: str | None) -> tuple[int, int, int]:
    """``#rrggbb`` → OpenCV BGR; the accent green for anything else."""
    value = (color or "").lstrip("#")
    if len(value) != 6:
        value = DEFAULT_COLOR.lstrip("#")
    try:
        r, g, b = (int(value[i : i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return hex_to_bgr(DEFAULT_COLOR)
    return b, g, r


def _readable_text(bgr: tuple[int, int, int]) -> tuple[int, int, int]:
    """Black or white, whichever reads better on ``bgr``."""
    b, g, r = bgr
    return (0, 0, 0) if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else (255, 255, 255)


def output_size(width: int, height: int, resolution: str) -> tuple[int, int]:
    """Even output size for ``resolution`` (never upscaled; H.264 needs even sides)."""
    target = RESOLUTIONS[resolution]
    if target is None or target >= height:
        return width - width % 2, height - height % 2
    out_w = round(width * target / height)
    return out_w - out_w % 2, target - target % 2


@functools.cache
def available_encoder() -> str:
    """``h264_nvenc`` if a tiny test encode works on this machine, else ``libx264``.

    Listing the encoder is not enough: under WSL2 ffmpeg often lists NVENC but fails to
    open it (missing libnvidia-encode or driver too old), so a real encode is tried once.
    DE: NVENC nur, wenn eine kleine Testkodierung klappt; unter WSL2 wird NVENC oft
    gelistet, lässt sich aber nicht öffnen.
    """
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=256x256:d=0.2",
                "-c:v",
                "h264_nvenc",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "libx264"
    return "h264_nvenc" if proc.returncode == 0 else "libx264"


def _encoder_args(encoder: str) -> list[str]:
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21"]


def _ffmpeg_cmd(
    dst: Path,
    *,
    width: int,
    height: int,
    fps: float,
    encoder: str,
    audio_src: Path | None,
    start_s: float,
    duration_s: float,
    extra: list[str],
    sound_always: bool = False,
) -> list[str]:
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{height}",
        "-r",
        f"{fps:.6f}",
        "-i",
        "-",
    ]
    if audio_src is not None:
        cmd += ["-ss", f"{start_s:.3f}", "-t", f"{duration_s:.3f}", "-i", str(audio_src)]
        # Silence after the sound ends: a short sound track must not cut the video.
        # DE: Stille nach dem Tonende: eine kurze Tonspur darf das Video nicht kürzen.
        cmd += ["-map", "0:v:0", "-map", "1:a:0?", "-af", "apad"]
        cmd += ["-c:a", "aac", "-b:a", "128k"]
    elif sound_always:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac", "-b:a", "128k"]
    cmd += _encoder_args(encoder)
    cmd += ["-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    cmd += ["-t", f"{duration_s:.3f}", *extra, str(dst)]
    return cmd


class ByFrame[T](Protocol):
    """Items per frame: a dict, or something that loads them as the render goes on.

    DE: Einträge je Frame: ein Dict oder etwas, das sie beim Rendern nachlädt.
    """

    def get(self, frame: int, /) -> list[T] | None: ...


def held_at[T](by_frame: ByFrame[T], frame_idx: int) -> list[T]:
    """Items shown on ``frame_idx``, holding the last frame for up to ``HOLD_FRAMES``."""
    for back in range(HOLD_FRAMES + 1):
        boxes = by_frame.get(frame_idx - back)
        if boxes is not None:
            return boxes
    return []


def draw_overlay(
    frame: np.ndarray,
    boxes: list[OverlayBox],
    styles: dict[int, TrackStyle],
    *,
    mode: str,
    labels: bool,
    scale: float,
) -> None:
    """Draw boxes/skeletons and labels in place, like the browser player.

    Coordinates are proxy pixels times ``scale``. Interpolated boxes (filled between
    detections) are drawn thinner, the burned-in stand-in for the browser's dashed line.
    DE: Boxen/Skelette und Beschriftungen wie im Browser zeichnen; interpolierte Boxen
    dünner (statt gestrichelt).
    """
    if mode == "none" and not labels:
        return
    base = max(1, round(2 * scale * frame.shape[0] / 720))
    font_scale = 0.5 * frame.shape[0] / 720 + 0.15
    for box in boxes:
        style = styles.get(box.track_no, TrackStyle(label=f"#{box.track_no}"))
        color = hex_to_bgr(style.color)
        thickness = max(1, base - 1) if box.interpolated else base
        p1 = (round(box.x1 * scale), round(box.y1 * scale))
        p2 = (round(box.x2 * scale), round(box.y2 * scale))
        if mode in ("boxes", "both"):
            cv2.rectangle(frame, p1, p2, color, thickness, cv2.LINE_AA)
        if mode in ("skeletons", "both") and box.keypoints and len(box.keypoints) >= 34:
            kp = box.keypoints
            for a, b in SKELETON_EDGES:
                ax, ay, bx, by = kp[2 * a], kp[2 * a + 1], kp[2 * b], kp[2 * b + 1]
                if min(ax, ay, bx, by) < 0:
                    continue
                cv2.line(
                    frame,
                    (round(ax * scale), round(ay * scale)),
                    (round(bx * scale), round(by * scale)),
                    color,
                    thickness,
                    cv2.LINE_AA,
                )
        if labels:
            _draw_label(frame, style.label, p1, color, font_scale)


@dataclass(frozen=True)
class BallPoint:
    x: float  # proxy pixels
    y: float
    interpolated: bool = False


def draw_ball(
    frame: np.ndarray, ball: dict[int, BallPoint], frame_idx: int, *, scale: float
) -> None:
    """Ball marker with a short trail, like the browser player.

    Filled = detected on this frame, ring = interpolated between detections; the trail
    gets thinner towards its old end (the browser fades it, which costs a blend here).
    DE: Ballmarke mit kurzer Spur wie im Player; gefüllt = erkannt, Ring = interpoliert;
    die Spur wird nach hinten dünner (statt Ausblenden, das hier eine Überblendung kostet).
    """
    current = ball.get(frame_idx)
    if current is None:
        return
    trail = [current]
    for back in range(1, BALL_TRAIL_FRAMES + 1):
        point = ball.get(frame_idx - back)
        if point is None:
            break
        trail.append(point)
    color = hex_to_bgr(BALL_COLOR)
    unit = frame.shape[0] / 720
    for i in range(1, len(trail)):
        thickness = max(1, round(3 * unit * (1 - i / (len(trail) + 1))))
        a, b = trail[i - 1], trail[i]
        cv2.line(
            frame,
            (round(a.x * scale), round(a.y * scale)),
            (round(b.x * scale), round(b.y * scale)),
            color,
            thickness,
            cv2.LINE_AA,
        )
    center = (round(current.x * scale), round(current.y * scale))
    radius = max(3, round(7 * unit))
    if current.interpolated:
        cv2.circle(frame, center, radius, color, max(1, round(2 * unit)), cv2.LINE_AA)
    else:
        cv2.circle(frame, center, radius, color, -1, cv2.LINE_AA)
        cv2.circle(frame, center, radius, (0, 0, 0), 1, cv2.LINE_AA)


def _draw_label(
    frame: np.ndarray,
    text: str,
    anchor: tuple[int, int],
    color: tuple[int, int, int],
    font_scale: float,
) -> None:
    """Filled tag in the team colour above the box's top-left corner."""
    weight = max(1, round(font_scale * 2))
    (tw, th), baseline = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, font_scale, weight)
    pad = max(2, th // 4)
    x = max(0, anchor[0])
    y = max(th + 2 * pad, anchor[1])
    cv2.rectangle(frame, (x, y - th - 2 * pad), (x + tw + 2 * pad, y), color, -1)
    cv2.putText(
        frame,
        text,
        (x + pad, y - pad),
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        _readable_text(color),
        weight,
        cv2.LINE_AA,
    )


@dataclass
class _MapLayout:
    x0: int
    y0: int
    width: int
    height: int
    scale: float
    background: np.ndarray


def _map_layout(frame_w: int, frame_h: int) -> _MapLayout:
    """Mini court map in the top-right corner: 9 × 18 m portrait with a 1 m margin.

    Same orientation as the app's minimap (net horizontal, y = 0 at the bottom). The
    background with the court lines is drawn once and blended on every frame.
    DE: Mini-Spielfeld oben rechts, gleiche Ausrichtung wie im App-Minimap; der
    Hintergrund mit Linien wird einmal gezeichnet.
    """
    height = max(60, round(frame_h * 0.38))
    scale = height / 20.0  # 18 m + 2 × 1 m margin
    width = round(11.0 * scale)
    margin = max(4, round(frame_h * 0.02))
    x0 = frame_w - width - margin
    y0 = margin
    background = np.zeros((height, width, 3), dtype=np.uint8)
    line = max(1, round(scale / 12))
    for ax, ay, bx, by in COURT_LINES_M:
        cv2.line(
            background,
            (round((ax + 1) * scale), round((19 - ay) * scale)),
            (round((bx + 1) * scale), round((19 - by) * scale)),
            (235, 235, 235),
            line,
            cv2.LINE_AA,
        )
    return _MapLayout(x0, y0, width, height, scale, background)


def draw_minimap(frame: np.ndarray, layout: _MapLayout, dots: list[MapDot]) -> None:
    """Blend the court panel into ``frame`` and draw players as labelled team-colour dots."""
    x0, y0, w, h = layout.x0, layout.y0, layout.width, layout.height
    if x0 < 0 or y0 + h > frame.shape[0]:
        return
    roi = frame[y0 : y0 + h, x0 : x0 + w]
    # Dark translucent panel so the map reads on any video; dots go on top unblended so
    # team colours stay true.
    # DE: Dunkles, halbtransparentes Feld; Punkte darüber ungemischt, damit die
    # Teamfarben stimmen.
    cv2.addWeighted(roi, 0.35, layout.background, 0.65, 0, dst=roi)
    radius = max(4, round(layout.scale * 0.6))
    font_scale = max(0.3, radius / 18)
    for dot in dots:
        center = (round((dot.x_m + 1) * layout.scale), round((19 - dot.y_m) * layout.scale))
        color = hex_to_bgr(dot.color)
        cv2.circle(roi, center, radius, color, -1, cv2.LINE_AA)
        if not dot.label:
            continue
        (tw, th), _ = cv2.getTextSize(dot.label, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 1)
        cv2.putText(
            roi,
            dot.label,
            (center[0] - tw // 2, center[1] + th // 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            font_scale,
            _readable_text(color),
            1,
            cv2.LINE_AA,
        )


def render_export(
    src: Path,
    dst: Path,
    *,
    boxes_by_frame: ByFrame[OverlayBox],
    styles: dict[int, TrackStyle],
    options: ExportOptions,
    dots_by_frame: ByFrame[MapDot] | None = None,
    ball_by_frame: dict[int, BallPoint] | None = None,
    audio_src: Path | None = None,
    encoder: str | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> ExportResult:
    """Render ``src`` (the CFR proxy) with the overlay into ``dst``.

    ``progress_callback(done, total)`` may raise (e.g. ``ExportCancelled``) to stop; the
    partial output is then deleted. Audio is taken from ``audio_src`` (the original —
    the proxy has none) when given and it has an audio stream.
    DE: ``src`` (CFR-Proxy) mit Overlay nach ``dst`` rendern. Der Callback darf eine
    Ausnahme werfen, um abzubrechen; die Teildatei wird dann gelöscht.
    """
    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise ValueError(f"could not open video {src}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 0
    end = options.frame_end if options.frame_end is not None else total_frames
    if total_frames:
        end = min(end, total_frames)
    if end <= options.frame_start:
        cap.release()
        raise ValueError("the selected range is outside the video")
    total = end - options.frame_start

    out_w, out_h = output_size(src_w, src_h, options.resolution)
    scale = out_h / src_h
    chosen = encoder or available_encoder()
    layout = _map_layout(out_w, out_h) if options.minimap else None
    panel = caption_panel(options.caption, out_w, out_h)
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = _ffmpeg_cmd(
        dst,
        width=out_w,
        height=out_h,
        fps=fps,
        encoder=chosen,
        audio_src=audio_src,
        start_s=options.frame_start / fps,
        duration_s=total / fps,
        extra=options.extra_ffmpeg_args,
        sound_always=options.sound_always,
    )
    logger.info("export %s → %s with %s (%dx%d)", src.name, dst.name, chosen, out_w, out_h)

    if options.frame_start:
        # One seek to the start of the range, then strictly sequential reads.
        # DE: Ein einziger Sprung an den Anfang, danach nur sequenziell lesen.
        cap.set(cv2.CAP_PROP_POS_FRAMES, options.frame_start)
    # Messages go to a file: a pipe nobody empties fills up and ffmpeg waits forever.
    # DE: Meldungen in eine Datei: eine volle Pipe hielte ffmpeg für immer an.
    log = tempfile.TemporaryFile()  # noqa: SIM115 - closed below, with the video
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=log)
    assert proc.stdin is not None
    done = 0
    try:
        for frame_idx in range(options.frame_start, end):
            ok, frame = cap.read()
            if not ok:
                break
            if (frame.shape[1], frame.shape[0]) != (out_w, out_h):
                frame = cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_AREA)
            draw_overlay(
                frame,
                held_at(boxes_by_frame, frame_idx),
                styles,
                mode=options.overlay,
                labels=options.labels,
                scale=scale,
            )
            if options.ball and ball_by_frame:
                draw_ball(frame, ball_by_frame, frame_idx, scale=scale)
            if layout is not None:
                draw_minimap(frame, layout, held_at(dots_by_frame or {}, frame_idx))
            if panel is not None:
                stamp(frame, panel)
            try:
                proc.stdin.write(np.ascontiguousarray(frame).tobytes())
            except BrokenPipeError:
                # ffmpeg exited (e.g. NVENC could not open); its exit code decides below.
                # DE: ffmpeg wurde beendet (z. B. NVENC nicht verfügbar); Exit-Code zählt.
                break
            done += 1
            if progress_callback is not None and (done % 25 == 0 or done == total):
                progress_callback(done, total)
        try:
            proc.stdin.close()
        except BrokenPipeError:
            pass
        code = proc.wait()
        log.seek(0)
        stderr = log.read().decode(errors="replace")
    except BaseException:
        proc.kill()
        proc.wait()
        dst.unlink(missing_ok=True)
        raise
    finally:
        cap.release()
        log.close()
    if code != 0:
        dst.unlink(missing_ok=True)
        if chosen == "h264_nvenc" and encoder is None:
            # NVENC can still fail on a real size/profile; retry once on the CPU.
            # DE: NVENC kann bei echter Größe scheitern; einmal mit der CPU wiederholen.
            logger.warning("NVENC export failed, retrying with libx264: %s", stderr[-500:])
            return render_export(
                src,
                dst,
                boxes_by_frame=boxes_by_frame,
                styles=styles,
                options=options,
                dots_by_frame=dots_by_frame,
                ball_by_frame=ball_by_frame,
                audio_src=audio_src,
                encoder="libx264",
                progress_callback=progress_callback,
            )
        raise RuntimeError(f"ffmpeg failed ({code}): {stderr[-500:]}")
    if done == 0:
        dst.unlink(missing_ok=True)
        raise ValueError("no frames decoded in the selected range")
    # Containers may announce a few frames too many; more missing means a cut-off video.
    # DE: Container melden evtl. ein paar Frames zu viel; mehr fehlende = gekürztes Video.
    if total - done > max(MISSING_FRAMES_OK, 0.001 * total):
        dst.unlink(missing_ok=True)
        raise RuntimeError(f"the video could only be read up to frame {done} of {total}")
    return ExportResult(frames=done, encoder=chosen, width=out_w, height=out_h)
