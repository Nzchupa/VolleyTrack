"""The "eco" pass: players and ball together, detailed only while the game is on (D41).

1. A small model finds the parts with play (``play.py``); the result is kept in a file.
2. One pass over the video: players on every 2nd frame during play and about five times a
   second in breaks, the ball on every frame during play only.
The breaks are thinned out, not skipped: with nothing at all between rallies every player
would get a new track each time, and distance and time on court would lose the breaks.
DE: Der "eco"-Lauf: Spieler und Ball zusammen, genau nur während des Spiels. Pausen werden
ausgedünnt statt übersprungen: sonst bekäme jeder Spieler nach jeder Pause einen neuen Track,
und Distanz und Zeit verlören die Pausen.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from volleytrack.cv import ball as ball_cv
from volleytrack.cv import play as play_cv
from volleytrack.cv.cooling import GpuCooler
from volleytrack.cv.decode import gpu_decoding_works, open_video, open_video_gpu
from volleytrack.cv.detect import (
    CropDetector,
    DetectionStream,
    DetectionSummary,
    Detector,
    UltralyticsDetector,
    detect_streams,
)
from volleytrack.cv.engines import accelerated
from volleytrack.cv.geometry import Court, CourtMap
from volleytrack.cv.ingest import ffprobe
from volleytrack.cv.schedule import FrameSchedule, idle_stride_for

logger = logging.getLogger("volleytrack.cv")

# Breaks: often enough that a walking player stays on one track (``track_video`` links these
# samples) and the gaps are filled as usual (≤ 0.5 s, SPEC §5.7). On the owner's clip 5 per
# second kept as many tracked seconds as every 2nd frame, 3 per second lost some.
# DE: Pausen: oft genug, dass ein gehender Spieler auf einem Track bleibt. Auf dem Clip des
# Besitzers verlor 5 pro Sekunde nichts gegenüber jedem 2. Frame, 3 pro Sekunde schon.
IDLE_SAMPLES_PER_S = 5.0
# Smaller than for the other presets: players and ball share the 6 GB of the laptop GPU.
# DE: Kleiner als sonst: Spieler und Ball teilen sich die 6 GB der Laptop-GPU.
BATCH_SIZE = 4
# Crops differ from video to video; rounding their size up lets them share an engine.
# DE: Ausschnitte unterscheiden sich je Video; Aufrunden lässt sie eine Engine teilen.
CROP_SHAPE_MULTIPLE = 128
# Players clicked and rallies entered by the owner count as play, with this much around them.
# DE: Angeklickte Spieler und eingetragene Ballwechsel zählen als Spiel, mit diesem Rand.
KEEP_MARGIN_S = 2.0

PLAY_FILE = "play.json"
PLAY_DIR = "play_detections"
SEARCH_SHARE = 0.1  # of the progress bar


@dataclass(frozen=True)
class PersonSpec:
    model: str
    imgsz: int
    stride: int
    crop: tuple[int, int, int, int] | None
    crop_imgsz: int | None
    label: str


@dataclass(frozen=True)
class BallSpec:
    model: str
    class_id: int | None
    imgsz: int
    label: str


@dataclass(frozen=True)
class EcoOptions:
    engines_dir: Path | None = None  # None: PyTorch only
    gpu_decode: bool = True
    pause_c: float = 80.0  # 0 switches the pauses off
    resume_c: float = 70.0


@dataclass
class EcoResult:
    person: DetectionSummary | None
    ball: DetectionSummary | None
    play: tuple[tuple[int, int], ...] | None  # None: the whole video was treated as play
    play_share: float
    engines: bool  # every heavy model ran on TensorRT
    gpu_decode: bool
    pauses: int
    paused_s: float
    elapsed_s: float  # looking for play + main pass, without loading or building models

    def describe(self) -> str:
        """Short text for the queue (DE: kurzer Text für die Warteschlange)."""
        parts = [
            f"play {self.play_share:.0%}" if self.play is not None else "whole video",
            "TensorRT" if self.engines else "PyTorch",
        ]
        if self.pauses:
            parts.append(f"cooled {round(self.paused_s / 60)} min")
        return ", ".join(parts)


# (kind "person" | "ball", model or engine file, input size, class id) → detector
MakeDetector = Callable[[str, str, "int | list[int]", "int | None"], Detector]
Report = Callable[[str, float], None]


def make_detector(
    kind: str, model: str, imgsz: int | list[int], class_id: int | None
) -> Detector:  # pragma: no cover - needs the gpu extra
    if kind == "ball":
        return ball_cv.make_ball_detector(model, imgsz, class_id)
    return UltralyticsDetector(model_name=model, imgsz=imgsz, task="pose")


def run_eco(
    src: Path,
    out_dir: Path,
    *,
    person: PersonSpec | None,
    ball: BallSpec | None,
    homography: Court | None,
    keep: list[tuple[int, int]] | None = None,
    options: EcoOptions | None = None,
    report: Report | None = None,
    make: MakeDetector = make_detector,
    cooler: GpuCooler | None = None,
) -> EcoResult:
    """Run the pass; writes ``detections/`` and/or ``ball_detections/`` below ``out_dir``.

    ``homography`` None means "do not look for breaks" (no calibration, or a training, where
    drills have no rallies). ``keep`` holds frame ranges that are play for sure.
    ``report(stage, fraction)`` gets the progress and may raise to stop.
    DE: Den Lauf ausführen. ``homography`` None: nicht nach Pausen suchen. ``keep``: Bereiche,
    die sicher Spiel sind. ``report`` darf zum Abbrechen eine Ausnahme werfen.
    """
    options = options or EcoOptions()
    say: Report = report or (lambda _stage, _fraction: None)
    fraction = 0.0

    def step(stage: str, start: float, end: float) -> Callable[[int, int], None]:
        def progress(done: int, total: int) -> None:
            nonlocal fraction
            fraction = start + (end - start) * (min(1.0, done / total) if total else 0.0)
            say(f"{stage} {done}/{total}", fraction)

        return progress

    if cooler is None:
        cooler = GpuCooler(
            options.pause_c,
            options.resume_c,
            on_wait=lambda t: say(f"GPU {t:.0f} °C, cooling down", fraction),
        )

    def rest() -> float:
        cooler()
        return cooler.paused_s

    meta = ffprobe(src)
    gpu_decode = options.gpu_decode and gpu_decoding_works(src)
    opener = open_video_gpu if gpu_decode else open_video

    # 1. Where is play? DE: 1. Wo wird gespielt?
    play: tuple[tuple[int, int], ...] | None = None
    searched = homography is not None and play_cv.can_search_play(
        homography, meta.width, meta.height
    )
    total_frames = round(meta.duration_s * meta.fps)
    search_s = 0.0
    if searched:
        assert homography is not None
        court = CourtMap.of(homography)
        sample_stride = max(1, round(meta.fps / play_cv.PLAY_SAMPLES_PER_S))
        # The file size stands for the video: the proxy is made anew only with a new video.
        # DE: Die Dateigröße steht für das Video.
        key = _digest(
            [play_cv.PLAY_VERSION, sample_stride, src.stat().st_size]
            + [np.round(court.homography, 9)]
            + ([round(court.lens.strength, 6)] if court.lens else [])
        )
        found = _load_play(out_dir / PLAY_FILE, key)
        if found is None:
            search_dir = out_dir / PLAY_DIR
            detector = make(
                "ball", play_cv.PLAY_MODEL, play_cv.PLAY_IMGSZ, ball_cv.COCO_SPORTS_BALL
            )
            summary = detect_streams(
                src,
                [
                    DetectionStream(
                        detections_dir=search_dir,
                        detector=detector,
                        schedule=FrameSchedule(sample_stride),
                        preset="play",
                        model=key,
                    )
                ],
                progress_callback=step("looking for play", 0.0, SEARCH_SHARE),
                between_batches=rest,
                open_video=opener,
            )[0]
            del detector
            search_s = summary.elapsed_s
            total_frames = summary.total_frames or total_frames
            found = {
                "play": play_cv.find_play(
                    ball_cv.read_candidates(search_dir),
                    homography=homography,
                    width_px=meta.width,
                    height_px=meta.height,
                    fps=meta.fps,
                    sample_stride=sample_stride,
                    total_frames=total_frames,
                ),
                "total_frames": total_frames,
            }
            _save_play(out_dir / PLAY_FILE, key, found)
        total_frames = found["total_frames"]
        if found["play"] is not None:
            margin = round(KEEP_MARGIN_S * meta.fps)
            sure = [(first - margin, last + margin) for first, last in keep or []]
            play = play_cv.merge_spans([*found["play"], *sure], total_frames=total_frames)

    # 2. Players and ball in one pass. DE: 2. Spieler und Ball in einem Durchlauf.
    start = SEARCH_SHARE if searched else 0.0
    # Another choice of frames is another pass: never continue one with the other.
    # DE: Andere Frames sind ein anderer Lauf: nie den einen mit dem anderen fortsetzen.
    frames_label = "all" if play is None else _digest(play)

    def building() -> None:
        say("building TensorRT engine (once, several minutes)", start)

    streams: list[DetectionStream] = []
    on_engine: list[bool] = []

    def heavy(
        kind: str, model: str, imgsz: int, class_id: int | None, size: tuple[int, int], multiple=32
    ) -> Detector:
        if kind == "ball" and ball_cv.is_ball_net(model):
            # So small that an engine would save nothing worth its build time.
            # DE: So klein, dass eine Engine ihre Bauzeit nicht einspielt.
            return make(kind, model, imgsz, class_id)
        detector, is_engine = accelerated(
            lambda name, shape: make(kind, name, shape, class_id),
            model,
            picture_size=size,
            imgsz=imgsz,
            batch=BATCH_SIZE,
            engines_dir=options.engines_dir,
            multiple=multiple,
            on_build=building,
        )
        on_engine.append(is_engine)
        return detector

    say("loading models", start)
    if person is not None:
        detector = heavy("person", person.model, person.imgsz, None, (meta.width, meta.height))
        if person.crop is not None and person.crop_imgsz is not None:
            x1, y1, x2, y2 = person.crop
            detector = CropDetector(
                detector,
                heavy(
                    "person",
                    person.model,
                    person.crop_imgsz,
                    None,
                    (x2 - x1, y2 - y1),
                    CROP_SHAPE_MULTIPLE,
                ),
                person.crop,
            )
        streams.append(
            DetectionStream(
                detections_dir=out_dir / "detections",
                detector=detector,
                schedule=FrameSchedule(
                    person.stride,
                    play,
                    idle_stride_for(meta.fps, person.stride, IDLE_SAMPLES_PER_S),
                ),
                batch_size=BATCH_SIZE,
                preset="eco",
                model=f"{person.label}|{frames_label}",
            )
        )
    if ball is not None:
        streams.append(
            DetectionStream(
                detections_dir=out_dir / "ball_detections",
                detector=heavy(
                    "ball", ball.model, ball.imgsz, ball.class_id, (meta.width, meta.height)
                ),
                schedule=FrameSchedule(1, play),
                batch_size=ball_cv.ball_batch_size(ball.model, BATCH_SIZE),
                preset=ball.label,
                model=f"{ball.model}|{frames_label}",
            )
        )
    paused_before = cooler.paused_s
    summaries = detect_streams(
        src,
        streams,
        progress_callback=step("detecting", start, 1.0),
        between_batches=lambda: rest() - paused_before,
        open_video=opener,
    )
    frames = total_frames or summaries[0].total_frames
    covered = FrameSchedule(1, play).count(frames)
    return EcoResult(
        person=summaries[0] if person is not None else None,
        ball=summaries[-1] if ball is not None else None,
        play=play,
        play_share=covered / frames if frames else 1.0,
        engines=bool(on_engine) and all(on_engine),
        gpu_decode=gpu_decode,
        pauses=cooler.pauses,
        paused_s=cooler.paused_s,
        elapsed_s=search_s + summaries[0].elapsed_s,
    )


def _digest(value) -> str:
    text = json.dumps(value, default=lambda v: np.asarray(v).tolist())
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def _load_play(path: Path, key: str) -> dict | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if data.get("key") != key:
        return None
    play = data["play"]
    return {
        "play": None if play is None else tuple((int(a), int(b)) for a, b in play),
        "total_frames": int(data["total_frames"]),
    }


def _save_play(path: Path, key: str, found: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"key": key, **found}))
    tmp.replace(path)
