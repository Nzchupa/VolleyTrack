"""Processor that runs the detection passes of the cloud preset on Modal (D39).

Everything else (other presets, tracking, postprocess, stats, export) is the local
processor unchanged: the cloud pass returns the same Parquet parts and checkpoint, so
the later stages cannot tell where detection ran.
DE: Prozessor, der die Erkennungsläufe des Cloud-Presets auf Modal ausführt. Alles
andere bleibt lokal; der Cloud-Lauf liefert dieselben Parquet-Teile und Checkpoints.
"""

from __future__ import annotations

import hashlib
import json
import logging
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.cloud.client import (
    CloudBackend,
    CloudPass,
    CloudPassCancelled,
    ModalBackend,
    run_cloud_pass,
)
from volleytrack.cloud.estimate import record_fps
from volleytrack.core.config import get_settings
from volleytrack.core.storage import Storage
from volleytrack.cv.detect import PRESETS, DetectionSummary
from volleytrack.db.models import Job, Video
from volleytrack.services.cloud import MEASURED_FPS_FILE
from volleytrack.worker.processor import JobCancelled, LocalGPUProcessor

logger = logging.getLogger("volleytrack.worker")


# One folder per video with files on Modal: ``upload.json`` (what is there) and the ids of
# running calls. Outside the video folder, so it survives deleting the video.
# DE: Ein Ordner je Video mit Dateien bei Modal; außerhalb des Video-Ordners, damit er das
# Löschen des Videos überlebt.
CLOUD_DIR = "cloud"
CLEANUP_EVERY_S = 60.0


def is_cloud_preset(preset: str | None) -> bool:
    cfg = PRESETS.get(preset or "")
    return bool(cfg and cfg.cloud)


class ModalProcessor(LocalGPUProcessor):
    """Local processor plus cloud detection for presets marked ``cloud``.

    DE: Lokaler Prozessor plus Cloud-Erkennung für Presets mit ``cloud``.
    """

    def __init__(
        self,
        storage: Storage,
        backend_factory: Callable[[], CloudBackend] = ModalBackend,
        *,
        poll_s: float = 3.0,
    ) -> None:
        super().__init__(storage)
        self._backend_factory = backend_factory
        self._backend: CloudBackend | None = None
        self._poll_s = poll_s
        self._next_cleanup = 0.0

    def backend(self) -> CloudBackend:
        if self._backend is None:
            self._backend = self._backend_factory()
        return self._backend

    @staticmethod
    def _prefix(video: Video) -> str:
        # Owner first, so v2 accounts never share a folder (CLAUDE.md §5.1).
        # DE: Owner zuerst, damit sich v2-Konten nie einen Ordner teilen.
        return f"{video.owner_id}/{video.id}"

    def _measured_path(self) -> Path:
        return self.storage.path_for(MEASURED_FPS_FILE)

    def _run(
        self,
        db: Session,
        job: Job,
        video: Video,
        spec: dict[str, Any],
        out_name: str,
        label: str,
        end: float,
    ) -> DetectionSummary:
        gpu = get_settings().MODAL_GPU

        def stage(text: str) -> None:
            job.stage = text
            db.commit()

        def progress(done: int, total: int) -> None:
            fraction = min(1.0, done / total) if total else 0.0
            job.progress = end * fraction
            job.stage = f"cloud {label} {done}/{total}"
            db.commit()

        # Before the upload: the video must not leave the laptop for a run that cannot start.
        # DE: Vor dem Upload: das Video soll nicht für einen unmöglichen Lauf in die Cloud.
        self.backend().check_deployed()
        marker = self._marker_dir(video.id)
        marker.mkdir(parents=True, exist_ok=True)
        (marker / "upload.json").write_text(
            json.dumps({"prefix": self._prefix(video), "proxy": True})
        )
        cloud_pass = CloudPass(
            spec=spec,
            local_video=self._path(video, "proxy.mp4"),
            video_key=f"{self._prefix(video)}/proxy.mp4",
            local_out=self._path(video, out_name),
            out_key=f"{self._prefix(video)}/{out_name}",
            call_file=marker / f"call_{out_name}.json",
            gpu=gpu,
        )
        try:
            result = run_cloud_pass(
                self.backend(),
                cloud_pass,
                stage=stage,
                progress=progress,
                is_cancelled=lambda: self._stored_status(db, job) != "running",
                poll_s=self._poll_s,
            )
        except CloudPassCancelled as exc:
            raise JobCancelled(job.id) from exc
        summary = DetectionSummary(
            frames_processed=int(result.get("frames_processed", 0)),
            total_frames=int(result.get("total_frames", 0)),
            detections=int(result.get("detections", 0)),
            elapsed_s=float(result.get("elapsed_s", 0.0)),
            frames_resumed=int(result.get("frames_resumed", 0)),
        )
        record_fps(self._measured_path(), spec["kind"], gpu, summary.processing_fps)
        return summary

    def _marker_dir(self, video_id: str) -> Path:
        return self.storage.path_for(f"{CLOUD_DIR}/{video_id}")

    def maintain(self, db: Session, *, force: bool = False) -> None:
        """Remove videos from Modal that no cloud job needs any more.

        Covers every way a run can end: finished, failed, cancelled, crashed, or the video
        was deleted in the app. It retries until Modal answers. Passes that stopped halfway
        keep only their coordinates there, so "Повторити" can continue.
        DE: Videos bei Modal entfernen, die kein Cloud-Job mehr braucht, egal wie der Lauf
        endete. Halb fertige Läufe behalten dort nur Koordinaten zum Fortsetzen.
        """
        now = time.monotonic()
        root = self.storage.path_for(CLOUD_DIR)
        if (now < self._next_cleanup and not force) or not root.is_dir():
            return
        self._next_cleanup = now + CLEANUP_EVERY_S
        for marker in sorted(root.iterdir()):
            try:
                self._clean_remote(db, marker)
            except Exception as exc:  # noqa: BLE001 - offline: try again on the next round
                logger.warning("cloud cleanup of video %s failed: %s", marker.name, exc)

    def _clean_remote(self, db: Session, marker: Path) -> None:
        video = db.get(Video, marker.name)
        active = db.scalars(
            select(Job.preset).where(
                Job.video_id == marker.name,
                Job.kind.in_(["detect", "ball"]),
                Job.status.in_(["queued", "running"]),
            )
        ).all()
        if any(is_cloud_preset(preset) for preset in active):
            return
        upload = marker / "upload.json"
        state = json.loads(upload.read_text())
        calls = sorted(marker.glob("call_*.json"))
        gone = video is None or video.media_deleted
        if not (calls or state["proxy"] or gone):
            return
        for call_file in calls:
            self.backend().cancel(json.loads(call_file.read_text())["call_id"])
            call_file.unlink()
        if gone:
            self.backend().remove(state["prefix"])
            shutil.rmtree(marker)
            return
        self.backend().remove(f"{state['prefix']}/proxy.mp4")
        upload.write_text(json.dumps({**state, "proxy": False}))

    def _process_detect(self, db: Session, job: Job, video: Video) -> None:
        if not is_cloud_preset(job.preset):
            super()._process_detect(db, job, video)
            return
        plan = self._detect_plan(db, video, job.preset or "cloud")
        spec = {
            "kind": "person",
            "model": plan.model,
            "imgsz": plan.imgsz,
            "stride": plan.stride,
            "preset": plan.preset,
            "model_label": plan.model_label,
            "crop": list(plan.crop) if plan.crop else None,
            "crop_imgsz": plan.crop_imgsz,
        }
        summary = self._run(db, job, video, spec, "detections", "detecting", 1.0)
        self._finish_detect(job, video, summary, plan.crop, where="cloud: ")

    def _process_ball(self, db: Session, job: Job, video: Video) -> None:
        if not is_cloud_preset(job.preset):
            super()._process_ball(db, job, video)
            return
        if not get_settings().BALL_ENABLED:
            job.stage = "skipped (BALL_ENABLED=false)"
            return
        plan = self._ball_plan(job.preset or "cloud")
        model = plan.model
        if plan.own_weights:
            model = self._upload_weights(Path(plan.model))
        spec = {
            "kind": "ball",
            "model": model,
            "imgsz": plan.imgsz,
            "stride": 1,
            "class_id": plan.class_id,
            "preset": plan.preset_label,
            "model_label": plan.model,
        }
        summary = self._run(db, job, video, spec, "ball_detections", "ball", 0.95)
        self._finish_ball(db, job, video, summary, where="cloud: ")

    def _upload_weights(self, local: Path) -> str:
        """Upload own ball weights once (keyed by content) and return their remote key.

        DE: Eigene Ballgewichte einmal hochladen (nach Inhalt) und den Schlüssel liefern.
        """
        if not local.is_file():
            raise ValueError(f"BALL_MODEL not found: {local}")
        digest = hashlib.sha256(local.read_bytes()).hexdigest()[:12]
        key = f"weights/{digest}-{local.name}"
        backend = self.backend()
        if backend.remote_size(key) != local.stat().st_size:
            backend.upload(local, key)
        return key
