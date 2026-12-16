"""Processor that runs the detection passes of the cloud preset on Modal (D39).

Everything else (other presets, tracking, postprocess, stats, export) is the local
processor unchanged: the cloud pass returns the same Parquet parts and checkpoint, so
the later stages cannot tell where detection ran.
DE: Prozessor, der die Erkennungsläufe des Cloud-Presets auf Modal ausführt. Alles
andere bleibt lokal; der Cloud-Lauf liefert dieselben Parquet-Teile und Checkpoints.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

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

        cloud_pass = CloudPass(
            spec=spec,
            local_video=self._path(video, "proxy.mp4"),
            video_key=f"{self._prefix(video)}/proxy.mp4",
            local_out=self._path(video, out_name),
            out_key=f"{self._prefix(video)}/{out_name}",
            call_file=self._path(video, f"cloud_call_{out_name}.json"),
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

    def _remove_remote_video(self, video: Video) -> None:
        """The proxy is only needed until the last cloud pass; do not keep it on Modal.

        DE: Der Proxy wird nur bis zum letzten Cloud-Lauf gebraucht; nicht bei Modal lassen.
        """
        try:
            self.backend().remove(f"{self._prefix(video)}/proxy.mp4")
        except Exception:  # noqa: BLE001 - cleanup must not fail a finished pass
            logger.warning("could not remove the cloud copy of video %s", video.id)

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
        if not get_settings().BALL_ENABLED:
            self._remove_remote_video(video)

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
        self._remove_remote_video(video)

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
