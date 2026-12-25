"""Processor interface and the local GPU processor.

DE: Processor-Schnittstelle und der lokale GPU-Prozessor.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Protocol

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from volleytrack.core.config import get_settings
from volleytrack.core.storage import Storage, write_text_atomic
from volleytrack.cv import ball as ball_cv
from volleytrack.cv import drawn_match
from volleytrack.cv.anchors import MATCH_WINDOW_S, Anchor, match_anchors_to_tracks
from volleytrack.cv.appearance import TrackLook
from volleytrack.cv.camera_motion import (
    CAMERA_MOTION_VERSION,
    CameraMotionSegment,
    detect_camera_motion,
)
from volleytrack.cv.detect import (
    PRESETS,
    CropDetector,
    DetectionSummary,
    Detector,
    UltralyticsDetector,
    detect_video,
    far_crop_imgsz,
    pass_interrupted,
)
from volleytrack.cv.eco import (
    IDLE_SAMPLES_PER_S,
    BallSpec,
    EcoOptions,
    EcoResult,
    PersonSpec,
    run_eco,
)
from volleytrack.cv.edits import replay
from volleytrack.cv.export_video import ExportOptions, render_export
from volleytrack.cv.flight import camera_from_court
from volleytrack.cv.geometry import (
    Court,
    CourtMap,
    court_volume_polygon,
    far_court_crop,
    visible_polygon,
)
from volleytrack.cv.identity import make_tracklets
from volleytrack.cv.ingest import extract_thumb, ffprobe, transcode_proxy
from volleytrack.cv.jumps import find_jumps
from volleytrack.cv.missed import long_pauses, quiet_rallies
from volleytrack.cv.postprocess import (
    apply_edits,
    compute_positions,
    estimated_boxes,
    fill_identity_gaps,
    foot_points,
    write_estimated_boxes,
    write_positions,
)
from volleytrack.cv.rallies import Rally as CvRally
from volleytrack.cv.rallies import activity_signal, base_track_no, detect_rallies, serving_teams
from volleytrack.cv.rally_check import check_rallies, people_on_court
from volleytrack.cv.recognise import people_of, sides_by_look
from volleytrack.cv.reel import ClipOverlay, ReelClip, render_reel
from volleytrack.cv.reuse import Kept
from volleytrack.cv.rows import Rows
from volleytrack.cv.schedule import idle_stride_for
from volleytrack.cv.serve_speed import measure_serve
from volleytrack.cv.sides import other_side, swapped, swapped_at, turn
from volleytrack.cv.stats import compute_stats
from volleytrack.cv.teams import (
    assign_teams_by_side,
    hex_to_lab,
    near_team_of,
    net_sides,
    sample_jersey_colors,
    spread_rows,
)
from volleytrack.cv.touches import PeopleIndex
from volleytrack.cv.track import read_track_table, track_video
from volleytrack.db.models import (
    Calibration,
    CameraMotion,
    Event,
    Job,
    Player,
    Rally,
    Team,
    Track,
    Video,
    utcnow,
)
from volleytrack.services import anchors as anchors_service
from volleytrack.services import demo as demo_service
from volleytrack.services import identities as identities_service
from volleytrack.services import jobs as jobs_service
from volleytrack.services import looks as looks_service
from volleytrack.services import measures as measures_service
from volleytrack.services import plays as plays_service
from volleytrack.services import rallies as rallies_service
from volleytrack.services import starters as starters_service
from volleytrack.services import track_edits as track_edits_service
from volleytrack.services import tracks as tracks_service
from volleytrack.services import video_export as video_export_service
from volleytrack.services.calibration import court_map
from volleytrack.services.videos import original_key

logger = logging.getLogger("volleytrack.worker")

# Results of the slow steps kept from run to run (``cv/reuse.py``); safe to delete.
# DE: Ergebnisse der langsamen Schritte von Lauf zu Lauf; dürfen gelöscht werden.
KEPT_JUMPS_FILE = "kept_jumps.json.gz"
KEPT_STATS_FILE = "kept_stats.json.gz"


@dataclass(frozen=True)
class DetectPlan:
    """What a person pass runs with (DE: Womit ein Personen-Durchlauf läuft)."""

    preset: str
    model: str
    imgsz: int
    stride: int
    crop: tuple[int, int, int, int] | None
    crop_imgsz: int | None
    model_label: str  # stored in the checkpoint; a resume needs the same label


@dataclass(frozen=True)
class BallPlan:
    """What a ball pass runs with (DE: Womit ein Ball-Durchlauf läuft)."""

    model: str
    own_weights: bool
    class_id: int | None
    imgsz: int
    preset_label: str


# Left in ``ball_detections/`` when the ball was already searched together with the players;
# the ball job then only builds the trajectory.
# DE: Liegt in ``ball_detections/``, wenn der Ball schon mit den Spielern gesucht wurde; der
# Ball-Job baut dann nur die Flugbahn.
BALL_DONE_FILE = "with_players.json"


# The same model as "eco" and "accurate", so its file is mostly there already.
# DE: Dasselbe Modell wie "eco" und "accurate", die Datei ist also meist schon da.
STARTERS_PRESET = "accurate"


class JobCancelled(Exception):
    """Raised inside a handler when the job was cancelled or deleted meanwhile."""


class Processor(Protocol):
    def process(self, db: Session, job: Job) -> None: ...

    def maintain(self, db: Session) -> None:
        """Called between jobs and while idle (DE: zwischen Jobs und im Leerlauf)."""
        ...


def eco_options(storage: Storage) -> EcoOptions:
    settings = get_settings()
    return EcoOptions(
        engines_dir=storage.path_for("models/engines") if settings.ECO_TENSORRT else None,
        gpu_decode=settings.ECO_GPU_DECODE,
        pause_c=settings.GPU_PAUSE_C,
        resume_c=settings.GPU_RESUME_C,
    )


class LocalGPUProcessor:
    """Processes jobs by calling the pure ``cv/`` functions (v1, SPEC §7)."""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

    def maintain(self, db: Session) -> None:
        return None

    def process(self, db: Session, job: Job) -> None:
        video = db.get(Video, job.video_id)
        if video is None:
            db.refresh(job)
            if job.status == "running":
                job.status = "failed"
                job.error = "video not found"
                job.finished_at = utcnow()
            db.commit()
            return
        handler = getattr(self, f"_process_{job.kind}", None)
        if handler is None:
            db.refresh(job)
            if job.status == "running":
                job.status = "failed"
                job.error = f"unknown job kind: {job.kind}"
                job.finished_at = utcnow()
            db.commit()
            return
        # Read the id once: after a rollback the instance is expired, and if its row was
        # deleted any attribute access raises.
        # DE: ID einmal lesen: nach einem Rollback ist die Instanz abgelaufen.
        job_id, job_kind = job.id, job.kind
        try:
            if job.preset and demo_service.is_demo(self.storage, video):
                job.preset = demo_service.PRESET
            handler(db, job, video)
            # Re-check so a cancel during the run is not overwritten.
            # DE: Erneut prüfen, damit ein Abbruch während des Laufs nicht überschrieben wird.
            if self._stored_status(db, job) == "running":
                job.status = "done"
                job.progress = 1.0
                job.finished_at = utcnow()
        except JobCancelled:
            logger.info("job %s stopped: cancelled or deleted", job_id)
            db.rollback()
        except Exception as exc:  # noqa: BLE001 - record any failure on the job row
            logger.exception("job %s (%s) failed", job_id, job_kind)
            db.rollback()
            if self._stored_status(db, job_id) == "running":
                job.status = "failed"
                job.error = str(exc)
                job.finished_at = utcnow()
                if job_kind not in jobs_service.SEPARATE_KINDS:
                    jobs_service.cancel_downstream(db, job)
                    # Show the failure on the video too, not only in the queue. A failed
                    # export leaves the processed video as it is.
                    # DE: Den Fehler auch am Video anzeigen; ein gescheiterter Export
                    # lässt das verarbeitete Video unverändert.
                    # An already processed video keeps its old results, so it stays usable.
                    # DE: Ein schon verarbeitetes Video behält seine alten Ergebnisse.
                    video.status = jobs_service.status_after_stop(self.storage, video, "failed")
        finally:
            self._commit_unless_deleted(db, job_id)

    def _check_cancelled(self, db: Session, job: Job) -> None:
        """Stop a long handler early once the job was cancelled or its video deleted.

        DE: Einen langen Handler früh beenden, wenn der Job abgebrochen/gelöscht wurde.
        """
        if self._stored_status(db, job) != "running":
            raise JobCancelled(job.id)

    @staticmethod
    def _commit_unless_deleted(db: Session, job_id: str) -> None:
        """Commit, unless the job/video rows were deleted meanwhile (then drop changes).

        Takes the id, not the instance: after a failed flush any attribute access raises
        PendingRollbackError (the crash in the worker log).
        DE: Committen, außer die Zeilen wurden gelöscht. Nimmt die ID, nicht die Instanz,
        denn nach einem fehlgeschlagenen Flush löst jeder Attributzugriff einen Fehler aus.
        """
        try:
            db.commit()
        except StaleDataError:
            db.rollback()
            logger.info("job %s: rows deleted during processing; changes dropped", job_id)

    def _stage_progress(
        self, db: Session, job: Job, stage: str, start: float, end: float
    ) -> Callable[[int, int], None]:
        """Progress callback for one stage: maps ``done/total`` into ``[start, end]``.

        Commits at most about once per second and stops the job when it was cancelled.
        DE: Fortschritts-Callback für eine Phase; committet höchstens ~1×/s und stoppt
        den Job, wenn er abgebrochen wurde.
        """
        last = 0.0

        def report(done: int, total: int) -> None:
            nonlocal last
            now = time.monotonic()
            if now - last < 1.0 and done < total:
                return
            last = now
            self._check_cancelled(db, job)
            fraction = min(1.0, done / total) if total else 0.0
            job.progress = start + (end - start) * fraction
            job.stage = f"{stage} {int(fraction * 100)}%"
            db.commit()

        job.progress = start
        job.stage = stage
        db.commit()
        return report

    @staticmethod
    def _stored_status(db: Session, job: Job | str) -> str | None:
        """Read the committed status without discarding pending changes on ``job``.

        ``db.refresh(job)`` would throw away unflushed changes (stage, status) because
        the session has autoflush off.
        DE: Den gespeicherten Status lesen, ohne ausstehende Änderungen an ``job`` zu
        verwerfen (``refresh`` würde sie bei autoflush=False verwerfen).
        """
        job_id = job if isinstance(job, str) else job.id
        return db.scalar(select(Job.status).where(Job.id == job_id))

    def _path(self, video: Video, key: str) -> Path:
        return self.storage.path_for(f"{video.storage_dir}/{key}")

    def _process_proxy(self, db: Session, job: Job, video: Video) -> None:
        if demo_service.is_demo(self.storage, video):
            demo_service.draw(
                self.storage, video, self._stage_progress(db, job, "drawing", 0.0, 0.5)
            )
        transcode_proxy(
            self.storage.path_for(original_key(video)),
            self._path(video, "proxy.mp4"),
            progress_callback=self._stage_progress(db, job, "transcoding", 0.0, 0.98),
        )
        extract_thumb(self._path(video, "proxy.mp4"), self._path(video, "thumb.jpg"))
        meta = ffprobe(self._path(video, "proxy.mp4"))
        video.fps = meta.fps
        video.width = meta.width
        video.height = meta.height
        video.codec = meta.codec
        video.duration_s = meta.duration_s
        video.status = "proxy_ready"

    def _far_crop(self, db: Session, video: Video) -> tuple[int, int, int, int] | None:
        """Far-half crop from the calibration, or None (not calibrated / not useful).

        DE: Ausschnitt der hinteren Hälfte aus der Kalibrierung, sonst None.
        """
        calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
        if calibration is None:
            return None
        meta = ffprobe(self._path(video, "proxy.mp4"))
        return far_court_crop(court_map(calibration, video), meta.width, meta.height)

    def _detect_plan(self, db: Session, video: Video, preset: str) -> DetectPlan:
        """Model, sizes and far-half crop of a person pass (shared by local and cloud).

        DE: Modell, Größen und Ausschnitt eines Personen-Durchlaufs (lokal und Cloud).
        """
        cfg = PRESETS[preset]
        crop = self._far_crop(db, video) if cfg.far_crop else None
        crop_imgsz = (
            far_crop_imgsz(crop, zoom=cfg.far_crop_zoom, max_size=cfg.far_crop_max)
            if crop is not None
            else None
        )
        model_label = cfg.model
        if crop is not None:
            # The crop is part of the config: a resume must not mix passes with and without it.
            # DE: Der Ausschnitt gehört zur Konfiguration; kein Fortsetzen über Varianten hinweg.
            model_label = f"{cfg.model}+far{list(crop)}@{crop_imgsz}"
        return DetectPlan(
            preset=preset,
            model=cfg.model,
            imgsz=cfg.imgsz,
            stride=cfg.stride,
            crop=crop,
            crop_imgsz=crop_imgsz,
            model_label=model_label,
        )

    @staticmethod
    def _person_detector(plan: DetectPlan, *, demo: bool) -> Detector:
        # The people of the demo match are drawn, so they are found by colour, without a model.
        # DE: Die Personen des Demo-Spiels sind gezeichnet und werden über die Farbe gefunden.
        make_detector = drawn_match.PixelDetector if demo else UltralyticsDetector
        detector: Detector = make_detector(model_name=plan.model, imgsz=plan.imgsz)
        if plan.crop is None or plan.crop_imgsz is None:
            return detector
        return CropDetector(
            detector, make_detector(model_name=plan.model, imgsz=plan.crop_imgsz), plan.crop
        )

    def _process_detect(self, db: Session, job: Job, video: Video) -> None:
        plan = self._detect_plan(db, video, job.preset or "balanced")
        if PRESETS[plan.preset].eco:
            self._detect_eco(db, job, video, plan)
            return
        job.stage = "detecting"

        def progress(frames_done: int, total: int) -> None:
            # Cancel/delete from the queue stops detection here, not only at the end.
            # DE: Abbrechen/Löschen stoppt die Erkennung hier, nicht erst am Ende.
            self._check_cancelled(db, job)
            job.progress = frames_done / total if total else 0.0
            job.stage = f"detecting {frames_done}/{total}"
            db.commit()

        detector = self._person_detector(plan, demo=demo_service.is_demo(self.storage, video))
        summary = detect_video(
            self._path(video, "proxy.mp4"),
            self._path(video, "detections"),
            detector,
            stride=plan.stride,
            preset=plan.preset,
            model=plan.model_label,
            progress_callback=progress,
        )
        self._finish_detect(job, video, summary, plan.crop)

    def _run_eco(
        self, db: Session, job: Job, video: Video, person: DetectPlan | None, ball: BallPlan | None
    ) -> EcoResult:
        """The shared pass of the "eco" preset (cv/eco.py, D41).

        DE: Der gemeinsame Lauf des Presets "eco".
        """
        last = ("", 0.0)

        def report(stage: str, fraction: float) -> None:
            nonlocal last
            kind = stage.split(" ", 1)[0]
            now = time.monotonic()
            if kind == last[0] and now - last[1] < 1.0:
                return
            last = (kind, now)
            self._check_cancelled(db, job)
            job.stage = stage
            job.progress = fraction
            db.commit()

        # Drills have no rallies, so nothing of a training is a break.
        # DE: Übungen haben keine Ballwechsel; im Training ist nichts eine Pause.
        event = db.get(Event, video.event_id)
        is_training = event is not None and event.kind == "training"
        calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
        search = calibration is not None and not is_training
        rallies = db.execute(
            select(Rally.frame_start, Rally.frame_end).where(
                Rally.video_id == video.id,
                # Also those whose borders the owner corrected.
                # DE: Auch die, deren Grenzen der Besitzer korrigiert hat.
                Rally.source.in_(("manual", rallies_service.EDITED)),
                Rally.deleted.is_(False),
            )
        )
        keep = [(int(first), int(last_frame)) for first, last_frame in rallies]
        keep += [(a.frame_idx, a.frame_idx) for a in anchors_service.video_anchors(db, video)]
        return run_eco(
            self._path(video, "proxy.mp4"),
            self._path(video, ""),
            person=person
            and PersonSpec(
                model=person.model,
                imgsz=person.imgsz,
                stride=person.stride,
                crop=person.crop,
                crop_imgsz=person.crop_imgsz,
                label=person.model_label,
            ),
            ball=ball
            and BallSpec(
                model=ball.model, class_id=ball.class_id, imgsz=ball.imgsz, label=ball.preset_label
            ),
            homography=court_map(calibration, video) if search and calibration else None,
            keep=keep,
            options=eco_options(self.storage),
            report=report,
        )

    def _detect_eco(self, db: Session, job: Job, video: Video, plan: DetectPlan) -> None:
        """Players and ball in one pass; the ball job then only builds the trajectory.

        DE: Spieler und Ball in einem Lauf; der Ball-Job baut dann nur die Flugbahn.
        """
        done_file = self._path(video, f"ball_detections/{BALL_DONE_FILE}")
        done_file.unlink(missing_ok=True)
        ball = self._ball_plan(plan.preset) if get_settings().BALL_ENABLED else None
        result = self._run_eco(db, job, video, plan, ball)
        assert result.person is not None
        self._finish_detect(job, video, result.person, plan.crop)
        job.stage = f"{job.stage}; {result.describe()}"
        if result.ball is not None and ball is not None:
            write_text_atomic(
                done_file,
                json.dumps(
                    {
                        "plan": [ball.model, ball.preset_label],
                        "frames_done": result.ball.frames_done,
                        "total_frames": result.ball.total_frames,
                        "detections": result.ball.detections,
                    }
                ),
            )

    def _ball_with_players(self, video: Video, plan: BallPlan) -> DetectionSummary | None:
        """Ball pass already done by the "eco" players job, if it still fits the settings.

        DE: Der schon im "eco"-Spielerjob erledigte Ball-Lauf, sofern er noch passt.
        """
        try:
            done = json.loads(self._path(video, f"ball_detections/{BALL_DONE_FILE}").read_text())
        except (OSError, ValueError):
            return None
        if done.get("plan") != [plan.model, plan.preset_label]:
            return None
        return DetectionSummary(
            frames_processed=0,
            total_frames=int(done["total_frames"]),
            detections=int(done["detections"]),
            elapsed_s=0.0,
            frames_resumed=int(done["frames_done"]),
        )

    @staticmethod
    def _finish_detect(
        job: Job,
        video: Video,
        summary: DetectionSummary,
        crop: tuple[int, int, int, int] | None,
        where: str = "",
    ) -> None:
        # Never report an empty pass as done: tracking would fail on it later.
        # DE: Einen leeren Lauf nie als fertig melden, sonst scheitert das Tracking.
        if summary.frames_done == 0:
            raise ValueError("detection decoded no frames from the proxy video")
        if summary.detections == 0:
            raise ValueError(
                f"no people detected in {summary.frames_done} frames; check the video/preset"
            )
        resumed = f", {summary.frames_resumed} resumed" if summary.frames_resumed else ""
        far = f", far half {crop[2] - crop[0]}x{crop[3] - crop[1]} px" if crop else ""
        job.stage = (
            f"{where}{summary.frames_done} frames{resumed} @ {summary.processing_fps:.1f} fps, "
            f"{summary.detections} boxes{far}"
        )
        job.progress = 1.0
        video.status = "processing"

    @staticmethod
    def _ball_plan(preset: str) -> BallPlan:
        """Weights, class and size of a ball pass; own fine-tuned weights win (SPEC §5.4b).

        DE: Gewichte, Klasse und Größe eines Ball-Durchlaufs; eigene Gewichte haben Vorrang.
        """
        settings = get_settings()
        cfg = ball_cv.BALL_PRESETS[preset]
        own_weights = bool(settings.BALL_MODEL)
        class_id = settings.BALL_CLASS_ID if own_weights else ball_cv.COCO_SPORTS_BALL
        imgsz = settings.BALL_IMGSZ or cfg.imgsz
        return BallPlan(
            model=settings.BALL_MODEL if own_weights else cfg.model,
            own_weights=own_weights,
            class_id=class_id,
            imgsz=imgsz,
            # Resume only with the same weights, class and size.
            # DE: Nur mit gleichen Gewichten, Klasse und Größe fortsetzen.
            preset_label=f"ball-{preset}-{class_id}-{imgsz}",
        )

    def _process_ball(self, db: Session, job: Job, video: Video) -> None:
        """Ball pass: raw candidates (resumable, immutable) → derived ball_track.parquet.

        A video without any ball found is not an error: stats simply get no ball hints.
        DE: Ball-Durchlauf: Rohkandidaten (fortsetzbar, unveränderlich) → abgeleitete
        ball_track.parquet. Kein Ball gefunden ist kein Fehler.
        """
        if not get_settings().BALL_ENABLED:
            job.stage = "skipped (BALL_ENABLED=false)"
            return
        preset = job.preset or "balanced"
        plan = self._ball_plan(preset)
        done_file = self._path(video, f"ball_detections/{BALL_DONE_FILE}")
        if PRESETS[preset].eco:
            summary = self._ball_with_players(video, plan)
            if summary is None:
                summary = self._run_eco(db, job, video, None, plan).ball
                assert summary is not None
            self._finish_ball(db, job, video, summary)
            # Used up: "Знайти м'яч" later searches again.
            # DE: Verbraucht: ein späteres "Знайти м'яч" sucht neu.
            done_file.unlink(missing_ok=True)
            return
        done_file.unlink(missing_ok=True)
        demo = demo_service.is_demo(self.storage, video)
        if demo:
            detector = drawn_match.PixelBallDetector()
        else:
            detector = ball_cv.make_ball_detector(plan.model, plan.imgsz, plan.class_id)
        summary = detect_video(
            self._path(video, "proxy.mp4"),
            self._path(video, "ball_detections"),
            detector,
            stride=1,
            batch_size=ball_cv.ball_batch_size(plan.model),
            preset=plan.preset_label,
            model=plan.model,
            progress_callback=self._stage_progress(db, job, "ball", 0.0, 0.95),
        )
        self._finish_ball(db, job, video, summary)

    def _finish_ball(
        self, db: Session, job: Job, video: Video, summary: DetectionSummary, where: str = ""
    ) -> None:
        if summary.frames_done == 0:
            raise ValueError("ball pass decoded no frames from the proxy video")
        self._stage_progress(db, job, "ball trajectory", 0.95, 1.0)
        track = self._build_ball_track(db, video)
        seen = sum(1 for row in track if not row["interpolated"])
        share = seen / summary.frames_done
        job.stage = f"{where}ball in {seen}/{summary.frames_done} frames ({share:.0%})"
        if summary.frames_processed:
            job.stage += f" @ {summary.processing_fps:.1f} fps"

    def _build_ball_track(self, db: Session, video: Video) -> list[dict]:
        """Derive ``ball_track.parquet`` from the raw ball candidates (CPU, seconds).

        Uses what is known at the time: the court volume if calibrated, and the boxes of
        people judged off the court once postprocess has run (a ball they hold is not in
        play). Postprocess calls this again, so the first processing gets both.
        DE: ``ball_track.parquet`` aus den Rohkandidaten ableiten; nutzt Feldvolumen und
        Boxen von Personen außerhalb des Feldes, sobald bekannt.
        """
        candidates_dir = self._path(video, "ball_detections")
        calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
        roi = None
        if calibration is not None and video.width and video.height:
            # Stored size, not ffprobe: the proxy may be deleted while statistics stay.
            # DE: Gespeicherte Größe statt ffprobe: der Proxy kann schon gelöscht sein.
            roi = court_volume_polygon(court_map(calibration, video), video.width, video.height)
        track = ball_cv.build_ball_track(
            ball_cv.read_candidates(candidates_dir),
            fps=video.fps or 25.0,
            width_px=float(video.width or 1920),
            roi=roi,
            blockers=self._off_court_boxes(db, video),
            params=ball_cv.track_params(candidates_dir),
        )
        ball_cv.write_ball_track(track, self._path(video, "ball_track.parquet"))
        return track

    def _off_court_boxes(self, db: Session, video: Video) -> dict[int, np.ndarray] | None:
        """Frame → boxes (N, 4) of people judged off the court; None before postprocess.

        DE: Frame → Boxen der Personen außerhalb des Feldes; None vor dem Postprocessing.
        """
        tracks_path = self._path(video, "tracks_raw.parquet")
        if not tracks_path.exists():
            return None
        info = identities_service.track_info(db, self.storage, video)
        off = {no for no, meta in info.items() if meta.get("player") is False}
        if not off:
            return None
        table = read_track_table(tracks_path)
        state = replay(track_edits_service.non_undone_edits(db, video.id))
        mask = np.isin(state.track_nos(table.track_no, table.frame_idx), list(off))
        order = np.argsort(table.frame_idx[mask], kind="stable")
        frames, first = np.unique(table.frame_idx[mask][order], return_index=True)
        per_frame = np.split(table.boxes[mask][order], first[1:])
        return dict(zip(frames.tolist(), per_frame, strict=False))

    def _process_track(self, db: Session, job: Job, video: Video) -> None:
        preset = PRESETS[job.preset or "balanced"]
        stride = preset.stride
        frame_rate = (video.fps or 25.0) / stride
        # Players clicked at calibration / set start help their tracks start (SPEC §5.6c).
        # DE: Angeklickte Spieler helfen ihren Tracks beim Start.
        anchors = [
            Anchor(key=a.id, frame_idx=a.frame_idx, x_px=a.x_px, y_px=a.y_px)
            for a in anchors_service.video_anchors(db, video)
        ]
        # The new run replaces the old one only when complete, and the owner's edits move
        # to it first: every run numbers people differently (SPEC §5.6).
        # DE: Der neue Lauf ersetzt den alten erst, wenn er fertig ist, und die Edits des
        # Besitzers ziehen vorher um: jeder Lauf nummeriert die Personen anders.
        tracks_path = self._path(video, "tracks_raw.parquet")
        new_path = tracks_path.with_suffix(".tmp")
        try:
            track_video(
                self._path(video, "detections"),
                new_path,
                frame_rate=frame_rate,
                stride=stride,
                max_sparse_frames=idle_stride_for(video.fps or 25.0, stride, IDLE_SAMPLES_PER_S)
                if preset.eco
                else 0,
                anchors=anchors,
                progress_callback=self._stage_progress(db, job, "tracking", 0.0, 0.3),
            )
            calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
            looks, cuts = looks_service.look_at_people(
                self.storage,
                video,
                new_path,
                court_map(calibration, video) if calibration else None,
                stop=JobCancelled,
                progress=self._stage_progress(db, job, "recognising players", 0.3, 0.95),
            )
        except BaseException:
            new_path.unlink(missing_ok=True)
            raise
        note = ""
        if tracks_path.exists():
            old, new = read_track_table(tracks_path), read_track_table(new_path)
            if old.same_as(new):
                new_path.unlink()
                looks_service.save_looks(self.storage, video, looks)
                job.stage = "tracks unchanged"
                return
            kept, total = track_edits_service.carry_over(db, video, old, new)
            if total:
                note = f", {kept}/{total} edits kept"
        if cuts:
            note = f", {cuts} mix-ups cut{note}"
        new_path.replace(tracks_path)
        looks_service.save_looks(self.storage, video, looks)
        # Slots belong to the old numbers until postprocess stitches new ones.
        # DE: Slots gehören zu den alten Nummern, bis das Postprocessing neue bildet.
        self._path(video, identities_service.IDENTITIES_FILE).unlink(missing_ok=True)
        tracks = tracks_service.populate_tracks(db, video, self.storage, fresh=True)
        job.stage = f"{tracks} tracks{note}"

    def _process_starters(self, db: Session, job: Job, video: Video) -> None:
        """Players at the start of a set, suggested on the calibration page (SPEC §5.6d).

        DE: Spieler am Satzbeginn als Vorschlag auf der Kalibrierseite.
        """
        calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
        if calibration is None:
            raise ValueError("video is not calibrated")
        plan = self._detect_plan(db, video, STARTERS_PRESET)
        demo = demo_service.is_demo(self.storage, video)

        def detect(clip: Path, folder: Path, stride: int) -> None:
            detect_video(
                clip,
                folder,
                self._person_detector(plan, demo=demo),
                stride=stride,
                resume=False,
                progress_callback=self._stage_progress(db, job, "detecting", 0.0, 0.7),
            )

        report: Callable[[int, int], None] | None = None

        def recognising(done: int, total: int) -> None:
            nonlocal report
            if report is None:
                report = self._stage_progress(db, job, "recognising players", 0.7, 1.0)
            report(done, total)

        found = starters_service.search(
            self.storage,
            video,
            court_map(calibration, video),
            int((job.checkpoint or {})["frame_idx"]),
            detect=detect,
            stop=JobCancelled,
            progress=recognising,
        )
        job.stage = f"{found} players found"

    def _process_postprocess(self, db: Session, job: Job, video: Video) -> None:
        calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
        if calibration is None:
            raise ValueError("video is not calibrated")
        homography = court_map(calibration, video)
        # Recompute from H rather than trust the stored polygon: calibrations saved before
        # the horizon fix hold a polygon off the court (all stats zero).
        # DE: Aus H neu berechnen statt dem gespeicherten Polygon zu trauen: vor dem
        # Horizont-Fix gespeicherte Kalibrierungen haben ein Polygon neben dem Feld.
        if video.width and video.height:
            polygon = visible_polygon(homography, video.width, video.height)
            calibration.visible_polygon = polygon.tolist()
        else:
            polygon = np.array(calibration.visible_polygon, dtype=np.float32)
        fps = video.fps or 25.0
        rows = Rows.read(self._path(video, "tracks_raw.parquet"))

        # Stages and their share of the progress bar (the two video passes dominate).
        # DE: Phasen und ihr Anteil am Fortschrittsbalken (die Videodurchläufe dominieren).
        segments = self._detect_camera_motion(
            db, video, calibration, fps, self._stage_progress(db, job, "camera motion", 0.0, 0.4)
        )
        self._stage_progress(db, job, "filtering tracks", 0.4, 0.45)
        # Edits first, so filters, teams, slots and positions all see the same tracks.
        # DE: Zuerst die Edits, damit Filter, Teams, Slots und Positionen dieselben Tracks
        # sehen.
        edits = track_edits_service.non_undone_edits(db, video.id)
        state = replay(edits)
        looks = looks_service.track_looks(self.storage, video, state)
        filtered = looks_service.filter_with_looks(
            state.renumbered(rows), homography, fps, state.kept, looks
        )
        deleted = [no for no, hidden in state.hidden.items() if hidden]
        kept_rows = filtered.kept_rows
        kept_rows = kept_rows.take(~np.isin(kept_rows.column("track_no"), deleted))
        edited = apply_edits(kept_rows, edits)
        positions = compute_positions(
            edited,
            homography=homography,
            visible_polygon=polygon,
            fps=fps,
            camera_motion_segments=segments,
            progress_callback=self._stage_progress(db, job, "positions", 0.45, 0.55),
        )
        tracks_service.populate_tracks(
            db, video, self.storage, hidden_track_nos=set(filtered.hidden_track_nos)
        )
        self._assign_teams(
            db,
            video,
            kept_rows,
            homography,
            calibration.near_side_team_id,
            self._stage_progress(db, job, "team colours", 0.55, 0.98),
            looks=looks,
        )
        # Stitch tracklets into stable player slots (needs the team of each track).
        # DE: Tracklets zu stabilen Spieler-Slots verbinden (braucht das Team je Track).
        self._stage_progress(db, job, "player identities", 0.98, 1.0)
        anchors = anchors_service.video_anchors(db, video)
        matches = match_anchors_to_tracks(
            kept_rows,
            [Anchor(key=a.id, frame_idx=a.frame_idx, x_px=a.x_px, y_px=a.y_px) for a in anchors],
            window_frames=max(1, round(MATCH_WINDOW_S * fps)),
        )
        anchor_by_id = {a.id: a for a in anchors}
        # A clicked player's team is the one clicked, whatever the jersey colour says.
        # DE: Das Team eines angeklickten Spielers ist das angeklickte, egal welche Farbe.
        clicked_team = {
            no: anchor_by_id[key].team_id
            for key, no in matches.items()
            if anchor_by_id[key].team_id
        }
        for track in db.scalars(select(Track).where(Track.video_id == video.id)):
            if track.track_no in clicked_team:
                track.team_id = clicked_team[track.track_no]
                track.team_confidence = 1.0
            if track.track_no in state.assigned and track.player_id is not None:
                # The number the owner gave beats both.
                # DE: Die vom Besitzer vergebene Nummer schlägt beides.
                track.team_id = state.assigned[track.track_no][0]
                track.team_confidence = 1.0
        # Commit, not flush: an open write would lock the database for the API while the
        # steps below compute.
        # DE: Commit statt Flush: ein offener Schreibvorgang sperrt die Datenbank für die
        # API, solange die folgenden Schritte rechnen.
        db.commit()
        _, read_numbers = identities_service.compute_identities(
            db,
            video,
            self.storage,
            kept_rows,
            homography,
            pins={no: f"{anchor_by_id[key].frame_idx}:{key}" for key, no in matches.items()},
            pin_sides={
                no: other_side(anchor_by_id[key].side)
                if swapped_at(anchor_by_id[key].frame_idx, video.side_switches or [])
                else anchor_by_id[key].side
                for key, no in matches.items()
            },
            side_switches=video.side_switches,
            looks=looks,
        )
        # With the owner's slot edits on top (the numbers follow the edited slots).
        # DE: Mit den Slot-Edits des Besitzers (Nummern folgen den bearbeiteten Slots).
        identities = identities_service.load_identities(db, self.storage, video)
        anchors_service.resolve_player_numbers(
            db, video, anchors, matches, identities, read_numbers
        )
        db.commit()

        # Bridge longer gaps of one player with an estimate (flagged, not in top speed).
        # DE: Längere Lücken eines Spielers geschätzt überbrücken (markiert).
        group_of: dict[str, str] = {}
        for track_id in set(positions.column("track_id").tolist()):
            raw_no = identities_service.resolve_track_no(track_id, edits)
            slot = identities.get(raw_no) if raw_no is not None else None
            if slot:
                group_of[track_id] = f"slot:{slot}"
        self._measure_jumps(video, edited, group_of, homography, fps, segments)
        estimates = fill_identity_gaps(positions, group_of, fps=fps, visible_polygon=polygon)
        write_positions(
            Rows.concat(
                [positions, Rows.of(estimates)] if estimates else [positions], positions.names
            ),
            self._path(video, "positions.parquet"),
        )
        boxes = estimated_boxes(estimates, edited, homography)
        for box in boxes:
            box["track_no"] = identities_service.resolve_track_no(box.pop("track_id"), edits)
        write_estimated_boxes(
            [b for b in boxes if b["track_no"] is not None],
            self._path(video, "estimated_boxes.parquet"),
        )
        # Rebuild the ball now that people off the court are known (cheap, no detection).
        # DE: Ball neu ableiten, jetzt da Personen außerhalb des Feldes bekannt sind.
        # Not from a search that was stopped half way: the last full result is better.
        # DE: Nicht aus einer abgebrochenen Suche: das letzte volle Ergebnis ist besser.
        ball_dir = self._path(video, "ball_detections")
        if any(ball_dir.glob("part-*.parquet")) and not pass_interrupted(ball_dir):
            self._build_ball_track(db, video)

    def _measure_jumps(
        self,
        video: Video,
        rows: Rows,
        person_of: dict[str, str],
        court: CourtMap,
        fps: float,
        moving: list[CameraMotionSegment],
    ) -> None:
        """Write ``jumps.json``: every jump of every player (SPEC §5.7b).

        Always written, so a video without the file is one processed before jumps existed.
        DE: ``jumps.json`` schreiben. Immer, damit ein Video ohne die Datei als eines erkennbar
        ist, das vor den Sprüngen verarbeitet wurde.
        """
        camera = (
            camera_from_court(court, video.width, video.height)
            if video.width and video.height
            else None
        )
        store = Kept(self._path(video, KEPT_JUMPS_FILE))
        found = (
            find_jumps(rows, court, camera, fps=fps, person_of=person_of, kept=store)
            if camera is not None
            else []
        )
        kept = [
            asdict(jump)
            for jump in found
            if not any(m.frame_start <= jump.frame_idx <= m.frame_end for m in moving)
        ]
        write_text_atomic(self._path(video, measures_service.JUMPS_FILE), json.dumps(kept))
        store.save()

    def _measure_serves(
        self,
        video: Video,
        plays: dict[str, dict],
        ball: list[dict],
        court: CourtMap | None,
        store: Kept,
    ) -> None:
        """Write ``serves.json``: per rally id the serve and its speed (SPEC §5.8c).

        DE: ``serves.json`` schreiben: je Ballwechsel-ID der Aufschlag und sein Tempo.
        """
        fps = video.fps or 25.0
        serves: dict[str, dict] = {}
        camera = (
            camera_from_court(court, video.width, video.height)
            if court is not None and plays and video.width and video.height
            else None
        )
        if camera is not None:
            seen = [point for point in ball if not point["interpolated"]]
            times_s = np.array([point["frame_idx"] for point in seen], dtype=np.float64) / fps
            pixels = np.array([(p["x_px"], p["y_px"]) for p in seen]).reshape(-1, 2)
            for rally_id, play in plays.items():
                measured = measure_serve(
                    play,
                    times_s,
                    pixels,
                    court,
                    camera,
                    fps=fps,
                    width_px=float(video.width),
                    kept=store,
                )
                if measured is None:
                    continue
                serve, speed = measured
                serves[rally_id] = {
                    "frame_idx": serve["frame"],
                    "track_id": str(serve["track_no"]),
                    "speed_mps": speed.speed_mps,
                    "error_mps": speed.error_mps,
                }
        write_text_atomic(self._path(video, measures_service.SERVES_FILE), json.dumps(serves))

    def _detect_camera_motion(
        self,
        db: Session,
        video: Video,
        calibration: Calibration,
        fps: float,
        progress: Callable[[int, int], None] | None = None,
    ):
        # Camera motion depends only on the proxy and the calibration, not on track edits:
        # reuse the last result so an edit does not rescan the whole video.
        # DE: Kamerabewegung hängt nur von Proxy und Kalibrierung ab, nicht von Edits:
        # letztes Ergebnis wiederverwenden, damit ein Edit nicht das ganze Video neu scannt.
        court = court_map(calibration, video)
        key = _cache_key(CAMERA_MOTION_VERSION, calibration.frame_idx, court.key(), fps)
        cached = self._cache_get(video, "camera_motion", key)
        if cached is not None:
            if progress:
                progress(1, 1)
            return [CameraMotionSegment(*segment) for segment in cached]
        if video.media_deleted:
            # Nothing left to look at: keep what was found while the video was there.
            # DE: Kein Video mehr da: es gilt, was damals gefunden wurde.
            stored = db.scalars(
                select(CameraMotion)
                .where(CameraMotion.video_id == video.id)
                .order_by(CameraMotion.frame_start)
            )
            return [CameraMotionSegment(m.frame_start, m.frame_end, m.shift_px) for m in stored]
        segments = detect_camera_motion(
            self._path(video, "proxy.mp4"),
            fps=fps,
            calibration_frame_idx=calibration.frame_idx,
            homography=court,
            progress_callback=progress,
        )
        self._cache_put(
            video,
            "camera_motion",
            key,
            [[s.frame_start, s.frame_end, s.shift_px] for s in segments],
        )
        db.execute(delete(CameraMotion).where(CameraMotion.video_id == video.id))
        for segment in segments:
            db.add(
                CameraMotion(
                    video_id=video.id,
                    frame_start=segment.frame_start,
                    frame_end=segment.frame_end,
                    shift_px=segment.shift_px,
                )
            )
        db.commit()
        return segments

    def _cache_get(self, video: Video, name: str, key: str):
        path = self._path(video, "postprocess_cache.json")
        try:
            entry = json.loads(path.read_text()).get(name)
        except (OSError, ValueError):
            return None
        if not isinstance(entry, dict) or entry.get("key") != key:
            return None
        return entry.get("value")

    def _cache_put(self, video: Video, name: str, key: str, value) -> None:
        path = self._path(video, "postprocess_cache.json")
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            data = {}
        data[name] = {"key": key, "value": value}
        write_text_atomic(path, json.dumps(data))

    def _assign_teams(
        self,
        db: Session,
        video: Video,
        rows: Rows,
        homography: Court,
        near_team_id: str | None,
        progress: Callable[[int, int], None] | None = None,
        looks: dict[int, TrackLook] | None = None,
    ) -> None:
        """Team per kept track: side of the net, checked by jersey colour (SPEC §5.6).

        Only the event's two teams are candidates, and only kept (on-court) tracks are
        sampled for colour, which skips the bench and the stands.
        DE: Team je behaltenem Track: Netzseite, mit Trikotfarbe geprüft. Nur die zwei
        Teams des Events; Farbe nur für behaltene Tracks (ohne Bank und Publikum).
        """
        event = db.get(Event, video.event_id)
        team_ids = [t for t in (event.team_a_id, event.team_b_id) if t] if event else []
        teams = [db.get(Team, team_id) for team_id in dict.fromkeys(team_ids)]
        teams = [team for team in teams if team is not None]
        # Drop automatic team guesses from earlier runs (e.g. before the event had teams, or
        # from an old pipeline); manual assignments (with a player) stay.
        # DE: Automatische Team-Zuordnungen früherer Läufe verwerfen; manuelle bleiben.
        known_teams: dict[str, str] = {}
        for track in db.scalars(select(Track).where(Track.video_id == video.id)):
            if track.team_id is not None:
                known_teams[str(track.track_no)] = track.team_id
            if track.player_id is None:
                track.team_id = None
                track.team_confidence = None
        if len(teams) < 2:
            return
        by_track = {
            str(no): track_rows.sorted_by("frame_idx")
            for no, track_rows in rows.groups("track_no").items()
        }
        # In the team frame a player keeps their half through a side switch.
        # DE: Im Team-Rahmen behält ein Spieler seine Hälfte über den Seitenwechsel hinweg.
        switches = video.side_switches or []
        court_paths = {
            track_id: (
                track_rows.column("t_s"),
                *turn(
                    *foot_points(track_rows, homography),
                    swapped(track_rows.column("frame_idx"), switches),
                ),
            )
            for track_id, track_rows in by_track.items()
        }
        track_near = net_sides(court_paths)
        if looks:
            xy = {int(no): (path[1], path[2]) for no, path in court_paths.items()}
            tracklets = make_tracklets(
                {int(no): track_rows for no, track_rows in by_track.items()},
                xy,
                dict.fromkeys(xy),
            )
            near = sides_by_look(
                people_of(tracklets, looks),
                {int(no): is_near for no, is_near in track_near.items()},
                {no: ys for no, (_, ys) in xy.items()},
            )
            track_near = {str(no): is_near for no, is_near in near.items()}
        track_colors = self._track_colors(video, by_track, progress)
        team_a, team_b = (
            {
                "name": team.id,
                "primary": hex_to_lab(team.color_primary),
                "libero": hex_to_lab(team.color_libero) if team.color_libero else None,
            }
            for team in teams[:2]
        )
        if video.media_deleted and near_team_id is None and not track_colors:
            near_team_id = near_team_of(track_near, known_teams, (teams[0].id, teams[1].id))
        assignment = assign_teams_by_side(
            track_near,
            track_colors,
            team_a,
            team_b,
            near_team=near_team_id,
            times_s={no: float(np.mean(path[0])) for no, path in court_paths.items()},
        )
        for track in db.scalars(select(Track).where(Track.video_id == video.id)):
            result = assignment.get(str(track.track_no))
            if result:
                track.team_id = result["team"]
                track.team_confidence = result["confidence"]

    def _track_colors(
        self,
        video: Video,
        by_track: dict[str, Rows],
        progress: Callable[[int, int], None] | None,
    ) -> dict[str, tuple[float, float, float]]:
        """Jersey colour per track, reading only the pieces of video not seen before.

        Colours are cached per piece of a raw track. Edits only regroup pieces: a merge
        reads nothing, a split reads the frames of its two parts.
        DE: Trikotfarbe je Track; gelesen werden nur noch nicht gesehene Videostücke. Der
        Cache gilt je Stück eines Roh-Tracks, Edits gruppieren die Stücke nur um.
        """
        raw_path = self._path(video, "tracks_raw.parquet")
        raw_stat = raw_path.stat() if raw_path.exists() else None
        key = _cache_key(
            raw_stat.st_size if raw_stat else 0, raw_stat.st_mtime_ns if raw_stat else 0
        )
        pieces: dict[str, dict[str, Rows]] = {
            track_id: {
                f"{raw_no}:{part[0]['frame_idx']}-{part[-1]['frame_idx']}": part
                for raw_no, part in rows.groups("raw_no").items()
            }
            for track_id, rows in by_track.items()
        }
        cached: dict = self._cache_get(video, "piece_colors", key) or {}
        missing = {
            name: part
            for parts in pieces.values()
            for name, part in parts.items()
            if name not in cached
        }
        if missing and video.media_deleted:
            # The video is gone: a new piece takes the colour of its raw track.
            # DE: Das Video ist weg: ein neues Stück erbt die Farbe seines Roh-Tracks.
            by_raw = {name.split(":")[0]: lab for name, lab in cached.items() if lab}
            cached = {**cached, **{name: by_raw.get(name.split(":")[0]) for name in missing}}
        elif missing:
            colors = sample_jersey_colors(
                self._path(video, "proxy.mp4"),
                [
                    {**row, "track_id": name}
                    for name, part in missing.items()
                    for row in spread_rows(part)
                ],
                fps=video.fps or 25.0,
                progress_callback=progress,
            )
            # None: looked at, no usable colour. DE: None: angesehen, keine brauchbare Farbe.
            for name in missing:
                lab = colors.get(name)
                cached[name] = [float(v) for v in lab] if lab is not None else None
            self._cache_put(video, "piece_colors", key, cached)
        elif progress:
            progress(1, 1)

        out: dict[str, tuple[float, float, float]] = {}
        for track_id, parts in pieces.items():
            seen = [(cached[name], len(part)) for name, part in parts.items() if cached[name]]
            if seen:
                lab = np.average([c for c, _ in seen], axis=0, weights=[n for _, n in seen])
                out[track_id] = (float(lab[0]), float(lab[1]), float(lab[2]))
        return out

    def _process_export(self, db: Session, job: Job, video: Video) -> None:
        """Render the video with the overlay into ``exports/{job_id}.mp4`` (SPEC §5.12).

        DE: Das Video mit Overlay nach ``exports/{job_id}.mp4`` rendern.
        """
        options = video_export_service.load_options(self.storage, video, job.id)
        if "clips" in options:
            self._render_reel(db, job, video, options)
            return
        self._stage_progress(db, job, "preparing", 0.0, 0.02)
        boxes, styles, dots = video_export_service.build_render_inputs(
            db, self.storage, video, options
        )
        result = render_export(
            self._path(video, "proxy.mp4"),
            self.storage.path_for(video_export_service.output_key(video, job.id)),
            boxes_by_frame=boxes,
            styles=styles,
            dots_by_frame=dots,
            ball_by_frame=video_export_service.ball_points(self.storage, video, options),
            options=ExportOptions(
                overlay=options["overlay"],
                labels=bool(options["labels"]),
                minimap=bool(options["minimap"]),
                # Older sidecars have no "ball" key: draw it, as the player does.
                # DE: Ältere Sidecars ohne "ball": zeichnen, wie der Player.
                ball=bool(options.get("ball", True)),
                resolution=options["resolution"],
                frame_start=int(options["frame_start"] or 0),
                frame_end=options["frame_end"],
            ),
            audio_src=video_export_service.audio_source(self.storage, video),
            progress_callback=self._stage_progress(db, job, "rendering", 0.02, 1.0),
        )
        job.stage = f"{result.frames} frames, {result.width}×{result.height}, {result.encoder}"

    def _render_reel(self, db: Session, job: Job, video: Video, options: dict) -> None:
        """Selected rallies and moments, also of other videos of the event, as one MP4.

        DE: Gewählte Ballwechsel und Momente, auch aus anderen Videos des Events, als MP4.
        """
        clips = []
        for part in options["clips"]:
            source = db.get(Video, part["video_id"])
            if source is None or not self._path(source, "proxy.mp4").exists():
                raise ValueError("video media is not available")
            part = {**options, **part}
            clips.append(
                ReelClip(
                    src=self._path(source, "proxy.mp4"),
                    audio_src=video_export_service.audio_source(self.storage, source),
                    options=ExportOptions(
                        overlay=part["overlay"],
                        labels=part["labels"],
                        minimap=part["minimap"],
                        ball=part["ball"],
                        resolution=part["resolution"],
                        frame_start=part["frame_start"],
                        frame_end=part["frame_end"],
                        caption=part["caption"],
                    ),
                    load=partial(self._clip_overlay, db, source, part),
                )
            )
        result = render_reel(
            clips,
            self.storage.path_for(video_export_service.output_key(video, job.id)),
            progress_callback=self._stage_progress(db, job, "rendering", 0.0, 0.98),
        )
        job.stage = f"{result.frames} frames, {result.width}×{result.height}, {result.encoder}"

    def _clip_overlay(self, db: Session, video: Video, options: dict) -> ClipOverlay:
        if not any(options[k] for k in ("labels", "minimap", "ball")) and (
            options["overlay"] == "none"
        ):
            return ClipOverlay()
        boxes, styles, dots = video_export_service.build_render_inputs(
            db, self.storage, video, options
        )
        ball = video_export_service.ball_points(self.storage, video, options)
        return ClipOverlay(boxes, styles, dots, ball)

    def _process_stats(self, db: Session, job: Job, video: Video) -> None:
        job.stage = "computing stats"
        positions = Rows.read(self._path(video, "positions.parquet"))
        fps = video.fps or 25.0
        track_meta = self._track_meta(db, video)
        store = Kept(self._path(video, KEPT_STATS_FILE))
        result = compute_stats(positions, fps=fps, track_meta=track_meta, kept=store)

        # Trainings skip auto rallies (SPEC §5.8); manual rallies are always kept.
        # DE: Trainings ohne Auto-Ballwechsel (SPEC §5.8); manuelle bleiben immer.
        event = db.get(Event, video.event_id)
        is_training = event is not None and event.kind == "training"
        auto = [] if is_training else detect_rallies(activity_signal(positions, fps=fps), fps=fps)
        ball = ball_cv.read_ball_track(self._path(video, "ball_track.parquet"))
        calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
        homography = court_map(calibration, video) if calibration else None
        # Ball moves auto rally bounds to the serve toss and the landing (SPEC §5.8).
        # DE: Der Ball verschiebt Auto-Grenzen auf Aufwurf und Aufprall (SPEC §5.8).
        landings: dict[int, int] = {}
        for rally in auto:
            hint = ball_cv.rally_hint(
                rally.frame_start, rally.frame_end, ball, fps=fps, homography=homography
            )
            found_end = rally.frame_end
            rally.frame_start, rally.frame_end = ball_cv.refine_rally_bounds(
                rally.frame_start, rally.frame_end, hint, fps=fps
            )
            if hint and hint["confidence"] == "high" and rally.frame_end != found_end:
                landings[rally.frame_end] = hint["end_frame"]
        auto = [
            CvRally(start, end)
            for start, end in ball_cv.separate_rallies([(r.frame_start, r.frame_end) for r in auto])
        ]
        # Movement alone also finds time-outs and misses aces (SPEC §5.8).
        # DE: Bewegung allein findet auch Auszeiten und übersieht Asse (SPEC §5.8).
        auto = [
            CvRally(start, end)
            for start, end in check_rallies(
                [(r.frame_start, r.frame_end) for r in auto],
                [int(p["frame_idx"]) for p in ball if not p.get("interpolated")],
                people_on_court(positions),
                fps=fps,
            )
        ]
        rallies_service.populate_rallies(db, video, auto)

        stored = db.scalars(
            select(Rally)
            .where(Rally.video_id == video.id, Rally.deleted.is_(False))
            .order_by(Rally.frame_start)
        ).all()
        track_teams = self._track_teams(db, video, positions, track_meta)
        teams = serving_teams(
            [(r.frame_start, r.frame_end) for r in stored],
            positions,
            track_teams,
            fps=fps,
        )
        # Ball hints for every rally, manual ones too; derived, so a JSON file (no DB).
        # DE: Ball-Hinweise für jeden Ballwechsel, auch manuelle; abgeleitet → JSON-Datei.
        hints = {}
        sides_of = {
            r.id: ball_cv.team_sides(positions, track_teams, r.frame_start, r.frame_end)
            for r in stored
        }
        for rally in stored:
            hints[rally.id] = ball_cv.rally_hint(
                rally.frame_start,
                rally.frame_end,
                ball,
                fps=fps,
                homography=homography,
                sides=sides_of[rally.id],
                landing_frame=landings.get(rally.frame_end) if rally.source == "auto" else None,
            )
        plays = self._find_plays(db, video, stored, sides_of, ball, homography, store)
        self._measure_serves(video, plays, ball, homography, store)
        self._look_for_missed(
            db, video, is_training, positions, track_teams, ball, homography, store
        )
        store.save()
        serving = dict(zip((r.id for r in stored), teams, strict=True))
        # The steps above take a while. What the owner corrected meanwhile must not be
        # overwritten; their correction has queued another run.
        # DE: Die Schritte oben dauern. Was der Besitzer inzwischen korrigiert hat, darf nicht
        # überschrieben werden; seine Korrektur hat einen weiteren Lauf eingereiht.
        db.commit()
        stored = db.scalars(
            select(Rally)
            .where(Rally.id.in_(serving), Rally.deleted.is_(False))
            .order_by(Rally.frame_start)
            .execution_options(populate_existing=True)
        ).all()
        for rally in stored:
            # The flight of the ball knows more than its lowest point in the picture.
            # DE: Der Flug des Balls weiß mehr als sein tiefster Punkt im Bild.
            if hints.get(rally.id) and (plays.get(rally.id) or {}).get("ending"):
                _use_ending(hints[rally.id], plays[rally.id])
        _reach_landings(stored, plays, video.fps or 25.0)
        write_text_atomic(self._path(video, "ball_hints.json"), json.dumps(hints, indent=2))
        write_text_atomic(self._path(video, plays_service.TOUCHES_FILE), json.dumps(plays))
        for rally in stored:
            # A sure ball hint (bounce seen) fills the point winner as 'auto'; a winner the
            # owner entered by hand is never replaced (SPEC §5.8a).
            # DE: Ein sicherer Ball-Hinweis (Aufprall gesehen) setzt den Punktgewinner als
            # 'auto'; ein von Hand gesetzter Gewinner wird nie ersetzt.
            if rally.point_source == "manual":
                continue
            hint = hints.get(rally.id) or {}
            winner = hint.get("winner_team_id") if hint.get("confidence") == "high" else None
            winner = (plays.get(rally.id) or {}).get("winner", {}).get("team_id") or winner
            rally.point_team_id = winner
            rally.point_source = "auto" if winner is not None else None
        servers = plays_service.servers(
            [
                plays_service.RallySpan(r.id, r.frame_start, r.frame_end, {}, bool(r.set_start))
                for r in stored
            ],
            plays,
            [serving[r.id] for r in stored],
            [r.point_team_id for r in stored],
            fps,
        )
        for rally, team_id in zip(stored, servers, strict=True):
            # Keep a serving team the owner set by hand.
            # DE: Ein von Hand gesetztes Aufschlagteam behalten.
            if rally.serving_source != "manual" and (
                rally.source != "manual" or rally.serving_team_id is None
            ):
                rally.serving_team_id = team_id
                rally.serving_source = "auto" if team_id is not None else None
        result["rallies"] = [
            {
                "frame_start": r.frame_start,
                "frame_end": r.frame_end,
                "source": r.source,
                "serving_team_id": r.serving_team_id,
                "point_team_id": r.point_team_id,
                "ball": hints.get(r.id),
            }
            for r in stored
        ]
        write_text_atomic(self._path(video, "stats.json"), json.dumps(result, indent=2))
        video.status = "processed"

    def _find_plays(
        self, db: Session, video: Video, rallies, sides_of, ball, court, store: Kept
    ) -> dict[str, dict]:
        """Serve, reception, set, attack … of every rally, and its winner (SPEC §5.8b).

        DE: Aufschlag, Annahme, Zuspiel, Angriff … jedes Ballwechsels und sein Gewinner.
        """
        tracks_path = self._path(video, "tracks_raw.parquet")
        if court is None or not ball or not rallies or not tracks_path.exists():
            return {}
        fps = video.fps or 25.0
        spans = [
            plays_service.RallySpan(
                id=r.id,
                frame_start=r.frame_start,
                frame_end=r.frame_end,
                sides=sides_of[r.id],
                set_start=bool(r.set_start),
            )
            for r in rallies
        ]
        info = identities_service.track_info(db, self.storage, video)
        people = PeopleIndex.read(
            tracks_path,
            plays_service.windows(spans, fps),
            court,
            fps=fps,
            renumber=replay(track_edits_service.non_undone_edits(db, video.id)).track_nos,
            players={no for no, track in info.items() if track["player"]},
            height_px=video.height,
        )
        return plays_service.find_plays(
            spans,
            ball,
            people,
            court,
            fps=fps,
            width_px=video.width,
            height_px=video.height,
            tracks=info,
            kept=store,
        )

    def _look_for_missed(
        self, db: Session, video: Video, is_training, positions, track_teams, ball, court, store
    ) -> None:
        """Write down where a rally may have been missed, for the score check (SPEC §5.8d).

        DE: Festhalten, wo ein Ballwechsel fehlen könnte, für den Abgleich mit dem Spielstand.
        """
        fps = video.fps or 25.0
        # Deleted ones too: the owner has said that there was no rally.
        # DE: Auch gelöschte: der Besitzer hat gesagt, dass dort keiner war.
        known = db.execute(
            select(Rally.frame_start, Rally.frame_end, Rally.deleted)
            .where(Rally.video_id == video.id)
            .order_by(Rally.frame_start)
        ).all()
        spans = [(start, end) for start, end, deleted in known if not deleted]
        dropped = [(start, end) for start, end, deleted in known if deleted]
        last_frame = max(positions.column("frame_idx"), default=0) if len(positions) else 0
        pauses = [] if is_training else long_pauses(spans, fps=fps, last_frame=int(last_frame))
        seen = [int(p["frame_idx"]) for p in ball if not p.get("interpolated")]
        found = [
            SimpleNamespace(id=f"missed:{lo}", frame_start=lo, frame_end=hi, set_start=True)
            for lo, hi in quiet_rallies(pauses, activity_signal(positions, fps=fps), seen, fps=fps)
            if not any(lo <= end and start <= hi for start, end in dropped)
        ]
        # The ball of the rallies around must not be taken for one of the pause.
        # DE: Der Ball der Nachbarn darf nicht für einen aus der Pause gehalten werden.
        loose = [p for p in ball if any(lo <= p["frame_idx"] <= hi for lo, hi in pauses)]
        sides = {
            r.id: ball_cv.team_sides(positions, track_teams, r.frame_start, r.frame_end)
            for r in found
        }
        plays = self._find_plays(db, video, found, sides, loose, court, store)
        plays_service.save_missed(self.storage, video, found, plays, fps)

    def _track_teams(
        self, db: Session, video: Video, positions: Rows, track_meta: dict[str, dict]
    ) -> dict[str, str]:
        """Map positions ``track_id`` → team id (assigned player first, then jersey colour).

        DE: ``track_id`` → Team-ID (zuerst zugeordneter Spieler, dann Trikotfarbe).
        """
        colour_team = {
            t.track_no: t.team_id
            for t in db.scalars(select(Track).where(Track.video_id == video.id))
            if t.team_id
        }
        mapping: dict[str, str] = {}
        for track_id in set(positions.column("track_id").tolist()):
            no = base_track_no(track_id)
            if no is None:
                continue
            meta = track_meta.get(str(no))
            team_id = (meta or {}).get("team_id") or colour_team.get(no)
            if team_id:
                mapping[track_id] = team_id
        return mapping

    def _track_meta(self, db: Session, video: Video) -> dict[str, dict]:
        """Map track id → {"team_id", "number"} from the assigned tracks table."""
        tracks = db.scalars(select(Track).where(Track.video_id == video.id)).all()
        player_ids = {t.player_id for t in tracks if t.player_id}
        players = (
            {
                p.id: (p.team_id, p.number)
                for p in db.scalars(select(Player).where(Player.id.in_(player_ids)))
            }
            if player_ids
            else {}
        )
        identities = identities_service.load_identities(db, self.storage, video)
        meta: dict[str, dict] = {}
        for track in tracks:
            if track.player_id and track.player_id in players:
                team_id, number = players[track.player_id]
                meta[str(track.track_no)] = {"team_id": team_id, "number": number}
            elif track.track_no in identities:
                # Unassigned tracks of one slot are one (still unnamed) player.
                # DE: Nicht zugeordnete Tracks eines Slots sind ein (noch namenloser) Spieler.
                meta[str(track.track_no)] = {
                    "team_id": track.team_id,
                    "identity": identities[track.track_no],
                }
        return meta


def _reach_landings(rallies: list[Rally], plays: dict[str, dict], fps: float) -> None:
    """An automatic rally lasts at least until the ball is down (rallies in order).

    DE: Ein automatischer Ballwechsel dauert mindestens, bis der Ball unten ist.
    """
    for k, rally in enumerate(rallies):
        ending = (plays.get(rally.id) or {}).get("ending")
        if rally.source != "auto" or not ending or not ending["seen"]:
            continue
        end = ending["frame"] + round(0.5 * fps)
        if k + 1 < len(rallies):
            end = min(end, rallies[k + 1].frame_start - 1)
        rally.frame_end = max(rally.frame_end, end)


def _use_ending(hint: dict, play: dict) -> None:
    """Put how the rally ended into its ball hint (DE: das Ende in den Ball-Hinweis eintragen)."""
    ending, winner = play["ending"], play["winner"]
    result = ending["result"]
    hint.update(
        landing_x_m=ending["x_m"],
        landing_y_m=ending["y_m"],
        landing_side=ending["side"] if result else None,
        landing={"in": "in", "net": "in", None: None}.get(result, "out"),
        result=result,
        winner_team_id=winner["team_id"],
        winner_by=winner["by"],
        confidence="high" if winner["confidence"] >= 0.6 else "low",
    )


def _cache_key(*parts) -> str:
    """Stable key for derived intermediate results (JSON of the inputs, hashed).

    DE: Stabiler Schlüssel für abgeleitete Zwischenergebnisse (Eingaben als JSON, gehasht).
    """
    return hashlib.sha1(json.dumps(parts, default=str).encode()).hexdigest()
