"""Processor interface and the local GPU processor.

DE: Processor-Schnittstelle und der lokale GPU-Prozessor.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol

import numpy as np
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.detect import PRESETS, UltralyticsDetector, detect_video
from volleytrack.cv.ingest import extract_thumb, ffprobe, transcode_proxy
from volleytrack.cv.postprocess import (
    apply_edits,
    compute_positions,
    filter_tracks,
    write_positions,
)
from volleytrack.cv.rallies import activity_signal, detect_rallies
from volleytrack.cv.stats import compute_stats
from volleytrack.cv.track import track_video
from volleytrack.db.models import Calibration, Job, Player, Track, Video, utcnow
from volleytrack.services import jobs as jobs_service
from volleytrack.services import rallies as rallies_service
from volleytrack.services import track_edits as track_edits_service
from volleytrack.services import tracks as tracks_service
from volleytrack.services.videos import original_key


class Processor(Protocol):
    def process(self, db: Session, job: Job) -> None: ...


class LocalGPUProcessor:
    """Processes jobs by calling the pure ``cv/`` functions (v1, SPEC §7)."""

    def __init__(self, storage: Storage) -> None:
        self.storage = storage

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
        try:
            handler(db, job, video)
            # Re-check so a cancel during the run is not overwritten.
            db.refresh(job)
            if job.status == "running":
                job.status = "done"
                job.progress = 1.0
        except Exception as exc:  # noqa: BLE001 - record any failure on the job row
            db.refresh(job)
            if job.status == "running":
                job.status = "failed"
                job.error = str(exc)
                jobs_service.cancel_downstream(db, job)
        finally:
            db.refresh(job)
            if job.status in ("done", "failed"):
                job.finished_at = utcnow()
            db.commit()

    def _path(self, video: Video, key: str) -> Path:
        return self.storage.path_for(f"{video.storage_dir}/{key}")

    def _process_proxy(self, db: Session, job: Job, video: Video) -> None:
        job.stage = "transcoding"
        transcode_proxy(self.storage.path_for(original_key(video)), self._path(video, "proxy.mp4"))
        extract_thumb(self._path(video, "proxy.mp4"), self._path(video, "thumb.jpg"))
        meta = ffprobe(self._path(video, "proxy.mp4"))
        video.fps = meta.fps
        video.width = meta.width
        video.height = meta.height
        video.codec = meta.codec
        video.duration_s = meta.duration_s
        video.status = "proxy_ready"

    def _process_detect(self, db: Session, job: Job, video: Video) -> None:
        preset = job.preset or "balanced"
        cfg = PRESETS[preset]
        job.stage = "detecting"
        detector = UltralyticsDetector(model_name=cfg.model, imgsz=cfg.imgsz)
        summary = detect_video(
            self._path(video, "proxy.mp4"),
            self._path(video, "detections"),
            detector,
            stride=cfg.stride,
        )
        job.stage = f"{summary.frames_processed} frames @ {summary.processing_fps:.1f} fps"
        video.status = "processing"

    def _process_track(self, db: Session, job: Job, video: Video) -> None:
        job.stage = "tracking"
        stride = PRESETS[job.preset or "balanced"].stride
        frame_rate = (video.fps or 25.0) / stride
        track_video(
            self._path(video, "detections"),
            self._path(video, "tracks_raw.parquet"),
            frame_rate=frame_rate,
        )

    def _process_postprocess(self, db: Session, job: Job, video: Video) -> None:
        job.stage = "post-processing"
        calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
        if calibration is None:
            raise ValueError("video is not calibrated")
        homography = np.array(calibration.homography)
        polygon = np.array(calibration.visible_polygon, dtype=np.float32)
        fps = video.fps or 25.0
        rows = pq.read_table(self._path(video, "tracks_raw.parquet")).to_pylist()
        filtered = filter_tracks(rows, homography=homography, fps=fps)
        edits = track_edits_service.non_undone_edits(db, video.id)
        edited = apply_edits(filtered.kept_rows, edits)
        positions = compute_positions(
            edited, homography=homography, visible_polygon=polygon, fps=fps
        )
        write_positions(positions, self._path(video, "positions.parquet"))
        tracks_service.populate_tracks(db, video, self.storage)

    def _process_stats(self, db: Session, job: Job, video: Video) -> None:
        job.stage = "computing stats"
        positions = pq.read_table(self._path(video, "positions.parquet")).to_pylist()
        fps = video.fps or 25.0
        track_meta = self._track_meta(db, video)
        rallies = detect_rallies(activity_signal(positions, fps=fps), fps=fps)
        result = compute_stats(positions, fps=fps, track_meta=track_meta)
        result["rallies"] = [
            {"frame_start": r.frame_start, "frame_end": r.frame_end} for r in rallies
        ]
        self._path(video, "stats.json").write_text(json.dumps(result, indent=2))
        rallies_service.populate_rallies(db, video, rallies)
        video.status = "processed"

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
        meta: dict[str, dict] = {}
        for track in tracks:
            if track.player_id and track.player_id in players:
                team_id, number = players[track.player_id]
                meta[str(track.track_no)] = {"team_id": team_id, "number": number}
        return meta
