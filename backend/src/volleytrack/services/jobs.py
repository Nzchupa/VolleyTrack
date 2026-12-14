"""Job services: query, claim, cancel, retry, and enqueueing the processing chain.

DE: Job-Services: Abfrage, Claim, Abbruch, Retry und das Anlegen der Verarbeitungskette.
"""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from volleytrack.db.models import Job, User, utcnow
from volleytrack.db.repositories import videos as videos_repo

PROCESSING_KINDS = ("detect", "track", "postprocess", "stats")


def list_jobs(db: Session, user: User, *, status: str | None = None) -> list[Job]:
    statement = select(Job).where(Job.owner_id == user.id).order_by(Job.created_at)
    if status is not None:
        statement = statement.where(Job.status == status)
    return list(db.scalars(statement))


def get_job(db: Session, user: User, job_id: str) -> Job | None:
    return db.scalar(select(Job).where(Job.id == job_id, Job.owner_id == user.id))


def cancel_job(db: Session, user: User, job_id: str) -> Job | None:
    job = get_job(db, user, job_id)
    if job is None:
        return None
    if job.status in ("queued", "running"):
        job.status = "cancelled"
        db.commit()
    return job


def retry_job(db: Session, user: User, job_id: str) -> Job | None:
    job = get_job(db, user, job_id)
    if job is None:
        return None
    if job.status in ("failed", "cancelled"):
        job.status = "queued"
        job.error = None
        job.progress = 0.0
        db.commit()
    return job


def claim_next_job(db: Session) -> Job | None:
    """Atomically claim the oldest queued job."""
    job = db.scalar(select(Job).where(Job.status == "queued").order_by(Job.created_at).limit(1))
    if job is None:
        return None
    result = db.execute(
        update(Job)
        .where(Job.id == job.id, Job.status == "queued")
        .values(status="running", started_at=utcnow())
    )
    db.commit()
    if result.rowcount == 0:
        return None
    db.refresh(job)
    return job


def recover_stuck_jobs(db: Session) -> int:
    """Reset jobs left in ``running`` (e.g. after a crash) back to ``queued``."""
    result = db.execute(
        update(Job).where(Job.status == "running").values(status="queued", started_at=None)
    )
    db.commit()
    return result.rowcount


def enqueue_process(db: Session, user: User, video_id: str, preset: str) -> None | str:
    """Enqueue detect → track → postprocess → stats for a video. Returns the video id or None."""
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    for kind in PROCESSING_KINDS:
        db.add(
            Job(
                owner_id=user.id,
                video_id=video_id,
                kind=kind,
                preset=preset if kind in ("detect", "track") else None,
            )
        )
    db.commit()
    return video_id
