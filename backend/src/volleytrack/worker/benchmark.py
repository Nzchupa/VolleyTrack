"""Compare presets on a piece of an own, calibrated video (GPU, by hand).

    uv run python -m volleytrack.worker.benchmark

Cuts a clip out of the newest calibrated video, runs the detection of each preset on it and
prints time, GPU temperature, energy and how much was found. Works in a temporary folder:
results in the app stay as they are.
DE: Presets auf einem Stück eines eigenen, kalibrierten Videos vergleichen (GPU, von Hand).
Arbeitet in einem temporären Ordner; Ergebnisse in der App bleiben unverändert.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import numpy as np
import typer
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.config import get_settings
from volleytrack.core.storage import LocalStorage
from volleytrack.cv import ball as ball_cv
from volleytrack.cv.cooling import query_gpu
from volleytrack.cv.detect import PRESETS, CropDetector, box_iou, detect_video
from volleytrack.cv.eco import BallSpec, PersonSpec, make_detector, run_eco
from volleytrack.cv.engines import missing_packages
from volleytrack.cv.ingest import ffprobe
from volleytrack.cv.rows import Rows
from volleytrack.db.models import Calibration, Job, Video
from volleytrack.db.session import get_session_factory
from volleytrack.services.calibration import court_map
from volleytrack.worker.processor import LocalGPUProcessor, eco_options

MATCH_MINUTES = 90
SURE_PERSON = 0.4  # confidence of players both presets should find


@dataclass
class Outcome:
    preset: str
    busy_s: float
    paused_s: float
    note: str
    people: Rows
    ball_frames: int
    temperature_c: list[float] = field(default_factory=list)
    power_w: list[float] = field(default_factory=list)


class _Sampler:
    """Reads GPU temperature and power every two seconds in the background.

    DE: Liest Temperatur und Leistung der GPU alle zwei Sekunden im Hintergrund.
    """

    def __init__(self) -> None:
        self.temperature_c: list[float] = []
        self.power_w: list[float] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(2.0):
            temperature, power = query_gpu("temperature.gpu", "power.draw")
            if temperature is not None:
                self.temperature_c.append(temperature)
            if power is not None:
                self.power_w.append(power)

    def __enter__(self) -> _Sampler:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join()


def run_preset(
    processor: LocalGPUProcessor, db: Session, video: Video, clip: Path, out: Path, preset: str
) -> Outcome:
    """Player and ball detection of one preset on ``clip``, as the worker does it.

    DE: Spieler- und Ballerkennung eines Presets auf ``clip``, wie im Worker.
    """
    person = processor._detect_plan(db, video, preset)
    ball = processor._ball_plan(preset)
    with _Sampler() as sampler:
        if PRESETS[preset].eco:
            calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
            assert calibration is not None
            result = run_eco(
                clip,
                out,
                person=PersonSpec(
                    person.model,
                    person.imgsz,
                    person.stride,
                    person.crop,
                    person.crop_imgsz,
                    person.model_label,
                ),
                ball=BallSpec(ball.model, ball.class_id, ball.imgsz, ball.preset_label),
                homography=court_map(calibration, video),
                options=eco_options(processor.storage),
                report=lambda stage, _f: typer.echo(f"\r  {stage:<60}", nl=False),
            )
            busy_s, paused_s = result.elapsed_s - result.paused_s, result.paused_s
            note = f"{result.describe()}, {'NVDEC' if result.gpu_decode else 'CPU'} decoding"
        else:
            detector = make_detector("person", person.model, person.imgsz, None)
            if person.crop is not None and person.crop_imgsz is not None:
                detector = CropDetector(
                    detector,
                    make_detector("person", person.model, person.crop_imgsz, None),
                    person.crop,
                )

            def progress(done: int, total: int) -> None:
                typer.echo(f"\r  {done}/{total}{'':<40}", nl=False)

            first = detect_video(
                clip,
                out / "detections",
                detector,
                stride=person.stride,
                progress_callback=progress,
            )
            second = detect_video(
                clip,
                out / "ball_detections",
                make_detector("ball", ball.model, ball.imgsz, ball.class_id),
                progress_callback=progress,
            )
            busy_s, paused_s, note = first.elapsed_s + second.elapsed_s, 0.0, "PyTorch"
    typer.echo("")
    meta = ffprobe(clip)
    track = ball_cv.build_ball_track(
        ball_cv.read_candidates(out / "ball_detections"),
        fps=meta.fps,
        width_px=float(meta.width),
        params=ball_cv.track_params(out / "ball_detections"),
    )
    return Outcome(
        preset=preset,
        busy_s=busy_s,
        paused_s=paused_s,
        note=note,
        people=ball_cv.read_candidates(out / "detections"),
        ball_frames=sum(1 for row in track if not row["interpolated"]),
        temperature_c=sampler.temperature_c,
        power_w=sampler.power_w,
    )


def found_share(reference: Rows, other: Rows) -> float | None:
    """Share of sure people in ``reference`` that ``other`` has too, on frames both looked at.

    DE: Anteil sicherer Personen aus ``reference``, die auch ``other`` hat (gemeinsame Frames).
    """
    names = ("x1", "y1", "x2", "y2")
    sure = reference.take(reference.column("conf") >= SURE_PERSON)
    a, b = sure.column("frame_idx"), other.column("frame_idx")
    boxes_a = np.column_stack([sure.column(n) for n in names])
    boxes_b = np.column_stack([other.column(n) for n in names])
    total = hit = 0
    for frame in np.intersect1d(a, b):
        overlap = box_iou(boxes_a[a == frame], boxes_b[b == frame])
        total += len(overlap)
        hit += int((overlap.max(axis=1) >= 0.5).sum())
    return hit / total if total else None


def summary_lines(outcomes: list[Outcome], clip_s: float) -> list[str]:
    """The table to send back (DE: die Tabelle zum Zurückschicken)."""
    base = outcomes[0]
    lines = [
        f"{'preset':<10}{'time':>8}{'pauses':>8}{'90 min':>9}{'temp':>7}{'max':>6}"
        f"{'energy':>9}{'players':>9}{'ball':>7}"
    ]
    for outcome in outcomes:
        hours = outcome.busy_s / clip_s * MATCH_MINUTES / 60
        temps, watts = outcome.temperature_c, outcome.power_w
        share = found_share(base.people, outcome.people)
        # Pauses are left out: the card idles in them, and they are listed on their own.
        # DE: Ohne Pausen: darin ruht die Karte, sie stehen in einer eigenen Spalte.
        energy = np.mean(watts) * (outcome.busy_s + outcome.paused_s) / 3600 if watts else None
        cells = [
            f"{outcome.busy_s:.0f} s",
            f"{outcome.paused_s:.0f} s",
            f"{hours:.1f} h",
            f"{np.mean(temps):.0f} C" if temps else "-",
            f"{max(temps):.0f} C" if temps else "-",
            f"{energy:.1f} Wh" if energy is not None else "-",
            f"{share:.0%}" if share is not None else "-",
            str(outcome.ball_frames),
        ]
        widths = (8, 8, 9, 7, 6, 9, 9, 7)
        row = "".join(f"{cell:>{width}}" for cell, width in zip(cells, widths, strict=True))
        lines.append(f"{outcome.preset:<10}{row}   {outcome.note}")
    lines += [
        "",
        f"90 min: this clip's speed for a whole match ({MATCH_MINUTES} min of video), no pauses.",
        "        A match has more breaks than a clip of rallies, so eco may do better there.",
        f"players: sure players of '{base.preset}' that the preset finds too, same frames.",
        "ball: frames with the ball found.",
    ]
    return lines


def benchmark(
    presets: Annotated[str, typer.Option(help="comma-separated, the first is the reference")] = (
        "accurate,eco"
    ),
    seconds: Annotated[int, typer.Option(help="length of the clip")] = 60,
    start: Annotated[float, typer.Option(help="start of the clip in the video, seconds")] = 0.0,
    video: Annotated[str, typer.Option(help="part of the file name; empty = newest")] = "",
) -> None:
    """Compare presets on a clip of an own calibrated video."""
    names = [name.strip() for name in presets.split(",") if name.strip()]
    for name in names:
        if name not in PRESETS or PRESETS[name].cloud:
            raise typer.BadParameter(f"no local preset {name!r}")
    storage = LocalStorage(get_settings().DATA_DIR)
    db = get_session_factory()()
    try:
        if db.scalar(select(Job.id).where(Job.status == "running").limit(1)):
            sys.exit("The app is processing a video right now; wait for it, then run this again.")
        candidates = db.scalars(
            select(Video)
            .join(Calibration, Calibration.video_id == Video.id)
            .where(Video.original_filename.contains(video))
            .order_by(Video.created_at.desc())
        )
        chosen = next((v for v in candidates if storage.exists(f"{v.storage_dir}/proxy.mp4")), None)
        if chosen is None:
            sys.exit("No calibrated video found. Calibrate one in the app first.")
        typer.echo(f"video: {chosen.original_filename}, {seconds} s from {start:.0f} s")
        missing = missing_packages()
        if missing:
            typer.echo(f"TensorRT off, missing: {', '.join(missing)} (scripts/setup-tensorrt.sh)")
        with tempfile.TemporaryDirectory(prefix="vt-bench-") as folder:
            work = Path(folder)
            clip = work / "clip.mp4"
            source = storage.path_for(f"{chosen.storage_dir}/proxy.mp4")
            command = ["ffmpeg", "-v", "error", "-ss", str(start), "-i", str(source)]
            command += ["-t", str(seconds), "-an", "-c:v", "libx264", "-preset", "veryfast"]
            subprocess.run([*command, "-crf", "18", "-pix_fmt", "yuv420p", str(clip)], check=True)
            clip_s = ffprobe(clip).duration_s
            processor = LocalGPUProcessor(storage)
            outcomes = []
            for name in names:
                typer.echo(f"{name}:")
                began = time.monotonic()
                outcomes.append(run_preset(processor, db, chosen, clip, work / name, name))
                typer.echo(f"  done in {time.monotonic() - began:.0f} s with loading")
        typer.echo("\n" + "\n".join(summary_lines(outcomes, clip_s)))
    finally:
        db.rollback()
        db.close()


if __name__ == "__main__":
    typer.run(benchmark)
