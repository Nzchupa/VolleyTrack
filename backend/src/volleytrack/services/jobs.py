"""Job services: query, claim, cancel, retry, and enqueueing the processing chain.

DE: Job-Services: Abfrage, Claim, Abbruch, Retry und das Anlegen der Verarbeitungskette.
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from volleytrack.db.models import Job, User, utcnow
from volleytrack.db.repositories import videos as videos_repo

# "ball" runs right after "detect" so both GPU passes stay together; "stats" uses it.
# DE: "ball" läuft direkt nach "detect", damit beide GPU-Läufe zusammenbleiben.
PROCESSING_KINDS = ("detect", "ball", "track", "postprocess", "stats")
PREDECESSOR = {
    PROCESSING_KINDS[i]: PROCESSING_KINDS[i - 1] for i in range(1, len(PROCESSING_KINDS))
}
UPSTREAM_FAILED = "upstream failed"


def list_jobs(db: Session, user: User, *, status: str | None = None) -> list[Job]:
    statement = select(Job).where(Job.owner_id == user.id).order_by(Job.created_at)
    if status is not None:
        statement = statement.where(Job.status == status)
    return list(db.scalars(statement))


def get_job(db: Session, user: User, job_id: str) -> Job | None:
    return db.scalar(select(Job).where(Job.id == job_id, Job.owner_id == user.id))


def cancel_downstream(db: Session, job: Job, *, error: str = UPSTREAM_FAILED) -> int:
    """Cancel the later jobs of the same chain (same video, created after ``job``)."""
    later = db.scalars(
        select(Job).where(
            Job.video_id == job.video_id,
            Job.created_at > job.created_at,
            Job.status.in_(["queued", "running"]),
        )
    ).all()
    for downstream in later:
        downstream.status = "cancelled"
        downstream.error = error
    return len(later)


def cancel_job(db: Session, user: User, job_id: str) -> Job | None:
    job = get_job(db, user, job_id)
    if job is None:
        return None
    if job.status in ("queued", "running"):
        job.status = "cancelled"
        cancel_downstream(db, job)
        db.commit()
    return job


FINISHED_STATUSES = ("done", "failed", "cancelled")


def delete_job(db: Session, user: User, job_id: str) -> bool | None:
    """Remove a finished job from the queue. ``None``: not found; ``False``: still active.

    DE: Einen beendeten Job aus der Warteschlange entfernen.
    """
    job = get_job(db, user, job_id)
    if job is None:
        return None
    if job.status not in FINISHED_STATUSES:
        return False
    db.delete(job)
    db.commit()
    return True


def clear_finished_jobs(db: Session, user: User) -> int:
    """Remove all finished jobs of the user from the queue."""
    jobs = db.scalars(
        select(Job).where(Job.owner_id == user.id, Job.status.in_(FINISHED_STATUSES))
    ).all()
    for job in jobs:
        db.delete(job)
    db.commit()
    return len(jobs)


def retry_job(db: Session, user: User, job_id: str) -> Job | None:
    job = get_job(db, user, job_id)
    if job is None:
        return None
    if job.status in ("failed", "cancelled"):
        job.status = "queued"
        job.error = None
        job.progress = 0.0
        downstream = db.scalars(
            select(Job).where(
                Job.video_id == job.video_id,
                Job.created_at > job.created_at,
                Job.status == "cancelled",
                Job.error == UPSTREAM_FAILED,
            )
        ).all()
        for item in downstream:
            item.status = "queued"
            item.error = None
            item.progress = 0.0
        db.commit()
    return job


def _is_ready(db: Session, job: Job) -> bool:
    """A chain job is ready only when its predecessor of the same video is done."""
    if job.kind == "proxy":
        return True
    predecessor_kind = PREDECESSOR.get(job.kind)
    if predecessor_kind is None:
        return True  # detect has no predecessor in the chain
    predecessor = db.scalar(
        select(Job)
        .where(
            Job.video_id == job.video_id,
            Job.kind == predecessor_kind,
            Job.created_at < job.created_at,
        )
        .order_by(Job.created_at.desc())
        .limit(1)
    )
    # No predecessor row (e.g. finished jobs were cleared from the queue, then an edit
    # queued postprocess + stats): nothing to wait for. Missing inputs fail the job.
    # DE: Kein Vorgänger (z. B. beendete Jobs entfernt): nichts abzuwarten.
    return predecessor is None or predecessor.status == "done"


def claim_next_job(db: Session) -> Job | None:
    """Atomically claim the next runnable job, preferring proxy jobs over GPU jobs."""
    job = db.scalar(
        select(Job)
        .where(Job.status == "queued", Job.kind == "proxy")
        .order_by(Job.created_at)
        .limit(1)
    )
    if job is None:
        for candidate in db.scalars(
            select(Job).where(Job.status == "queued", Job.kind != "proxy").order_by(Job.created_at)
        ):
            if _is_ready(db, candidate):
                job = candidate
                break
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
    """Enqueue detect → ball → track → postprocess → stats. Returns the video id or None."""
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    base = utcnow()
    for index, kind in enumerate(PROCESSING_KINDS):
        db.add(
            Job(
                owner_id=user.id,
                video_id=video_id,
                kind=kind,
                preset=preset if kind in ("detect", "ball", "track") else None,
                created_at=base + timedelta(microseconds=index),
            )
        )
    db.commit()
    return video_id


def enqueue_ball(db: Session, user: User, video_id: str, preset: str) -> None | str:
    """Enqueue only the ball pass + stats for an already processed video.

    Lets the owner add the ball to old videos without re-detecting players.
    DE: Nur Ball-Durchlauf + Statistik für ein bereits verarbeitetes Video anlegen.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    base = utcnow()
    db.add(Job(owner_id=user.id, video_id=video_id, kind="ball", preset=preset, created_at=base))
    db.add(
        Job(
            owner_id=user.id,
            video_id=video_id,
            kind="stats",
            created_at=base + timedelta(microseconds=1),
        )
    )
    db.commit()
    return video_id
