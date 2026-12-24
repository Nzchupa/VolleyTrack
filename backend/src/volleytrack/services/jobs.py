"""Job services: query, claim, cancel, retry, and enqueueing the processing chain.

DE: Job-Services: Abfrage, Claim, Abbruch, Retry und das Anlegen der Verarbeitungskette.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Event, Job, User, Video, utcnow
from volleytrack.db.repositories import videos as videos_repo

# "ball" runs right after "detect" so both GPU passes stay together; "stats" uses it.
# DE: "ball" läuft direkt nach "detect", damit beide GPU-Läufe zusammenbleiben.
PROCESSING_KINDS = ("detect", "ball", "track", "postprocess", "stats")
# What a correction asks for: short, and without the GPU.
# DE: Was eine Korrektur auslöst: kurz und ohne GPU.
RECOMPUTE_KINDS = ("postprocess", "stats")
UPSTREAM_FAILED = "upstream failed"
EXPORT_KIND = "export"
# Finds the players at the start of a set (services/starters.py).
# DE: Findet die Spieler am Satzbeginn (services/starters.py).
STARTERS_KIND = "starters"
# Not steps of the processing chain: they stop nothing and nothing waits for them.
# DE: Keine Schritte der Verarbeitungskette: sie stoppen nichts, und nichts wartet auf sie.
SEPARATE_KINDS = (EXPORT_KIND, STARTERS_KIND)
ACTIVE_STATUSES = ("queued", "running")


class AlreadyProcessing(Exception):
    """The video already has an unfinished processing run (DE: Verarbeitung läuft schon)."""


def _chain_window(job: Job) -> tuple[datetime, datetime]:
    """Jobs enqueued together are 1 µs apart, so this range holds exactly one chain.

    DE: Zusammen angelegte Jobs liegen 1 µs auseinander; der Bereich fasst genau eine Kette.
    """
    span = timedelta(microseconds=len(PROCESSING_KINDS))
    return job.created_at - span, job.created_at + span


def status_after_stop(storage: Storage, video: Video, otherwise: str) -> str:
    """Video status after a run failed or was cancelled: old results still count.

    DE: Videostatus nach Fehler/Abbruch: alte Ergebnisse gelten weiter.
    """
    done = storage.exists(f"{video.storage_dir}/stats.json")
    return "processed" if done else otherwise


def list_jobs(db: Session, user: User, *, status: str | None = None) -> list[Job]:
    statement = select(Job).where(Job.owner_id == user.id).order_by(Job.created_at)
    if status is not None:
        statement = statement.where(Job.status == status)
    return list(db.scalars(statement))


def list_jobs_with_names(
    db: Session, user: User, *, status: str | None = None
) -> list[tuple[Job, str, str, str]]:
    """Jobs with event id, event title and video file name.

    DE: Jobs mit Event-ID, Eventtitel und Videodateiname.
    """
    statement = (
        select(Job, Video.event_id, Event.title, Video.original_filename)
        .join(Video, Video.id == Job.video_id)
        .join(Event, Event.id == Video.event_id)
        .where(Job.owner_id == user.id)
        .order_by(Job.created_at)
    )
    if status is not None:
        statement = statement.where(Job.status == status)
    return [tuple(row) for row in db.execute(statement)]


def get_job(db: Session, user: User, job_id: str) -> Job | None:
    return db.scalar(select(Job).where(Job.id == job_id, Job.owner_id == user.id))


def cancel_downstream(db: Session, job: Job, *, error: str = UPSTREAM_FAILED) -> int:
    """Cancel the later jobs of the same chain (enqueued together with ``job``).

    Separately queued work (another run, a refresh after an edit) is left alone.

    Exports and searches for players are not part of the chain: cancelling one stops
    nothing else.
    DE: Exporte und Spielersuchen gehören nicht zur Kette: ihr Abbruch stoppt nichts anderes.
    """
    if job.kind in SEPARATE_KINDS:
        return 0
    later = db.scalars(
        select(Job).where(
            Job.video_id == job.video_id,
            Job.kind.not_in(SEPARATE_KINDS),
            Job.created_at > job.created_at,
            Job.created_at <= _chain_window(job)[1],
            Job.status.in_(ACTIVE_STATUSES),
        )
    ).all()
    for downstream in later:
        downstream.status = "cancelled"
        downstream.error = error
    return len(later)


def cancel_job(db: Session, user: User, job_id: str, storage: Storage | None = None) -> Job | None:
    job = get_job(db, user, job_id)
    if job is None:
        return None
    if job.status in ("queued", "running"):
        job.status = "cancelled"
        cancel_downstream(db, job)
        video = db.get(Video, job.video_id)
        if (
            storage is not None
            and video is not None
            and job.kind not in SEPARATE_KINDS
            and video.status == "processing"
        ):
            video.status = status_after_stop(storage, video, "calibrated")
        db.commit()
    return job


FINISHED_STATUSES = ("done", "failed", "cancelled")


def delete_job(db: Session, user: User, job_id: str, storage: Storage | None = None) -> bool | None:
    """Remove a finished job from the queue. ``None``: not found; ``False``: still active.

    Removing an export job also deletes its MP4.
    DE: Einen beendeten Job aus der Warteschlange entfernen; bei Exporten auch die MP4.
    """
    job = get_job(db, user, job_id)
    if job is None:
        return None
    if job.status not in FINISHED_STATUSES:
        return False
    if storage is not None:
        from volleytrack.services.video_export import delete_export_files

        delete_export_files(db, storage, job)
    db.delete(job)
    db.commit()
    return True


def clear_finished_jobs(db: Session, user: User) -> int:
    """Remove all finished jobs of the user from the queue.

    Finished exports stay: their row is the download link (removed one by one instead).
    DE: Fertige Exporte bleiben: ihre Zeile ist der Download-Link.
    """
    jobs = db.scalars(
        select(Job).where(
            Job.owner_id == user.id,
            Job.status.in_(FINISHED_STATUSES),
            ~((Job.kind == EXPORT_KIND) & (Job.status == "done")),
        )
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
        start, end = _chain_window(job)
        chain = (
            []
            if job.kind in SEPARATE_KINDS
            else db.scalars(
                select(Job).where(
                    Job.video_id == job.video_id,
                    Job.kind.not_in(SEPARATE_KINDS),
                    Job.created_at.between(start, end),
                    Job.status.in_(["failed", "cancelled"]),
                )
            ).all()
        )
        for item in chain:
            # Earlier unfinished steps are needed too; later ones only if they stopped
            # because of this one.
            # DE: Frühere unfertige Schritte sind nötig; spätere nur, wenn sie wegen
            # dieses Schritts gestoppt wurden.
            if item.created_at > job.created_at and item.error != UPSTREAM_FAILED:
                continue
            item.status = "queued"
            item.error = None
            item.progress = 0.0
        db.commit()
    return job


def _is_ready(db: Session, job: Job) -> bool:
    """A job waits only for earlier work on the same video that will still run.

    Finished, failed and cancelled jobs never block: a failure already cancelled its own
    chain, and an edit made afterwards works on the results that are there. Exports are
    never waited for.
    DE: Ein Job wartet nur auf frühere Arbeit am selben Video, die noch laufen wird.
    Beendete, gescheiterte und abgebrochene Jobs blockieren nie.
    """
    if job.kind in ("proxy", STARTERS_KIND):
        return True
    busy = db.scalar(
        select(Job.id)
        .where(
            Job.video_id == job.video_id,
            Job.id != job.id,
            Job.kind.not_in(SEPARATE_KINDS),
            Job.status.in_(ACTIVE_STATUSES),
            Job.created_at < job.created_at,
        )
        .limit(1)
    )
    return busy is None


def _check_not_processing(db: Session, video_id: str) -> None:
    """Two runs of one video would do (and in the cloud: cost) the same twice.

    DE: Zwei Läufe eines Videos täten (und kosteten in der Cloud) dasselbe doppelt.
    """
    busy = db.scalar(
        select(Job.id)
        .where(
            Job.video_id == video_id,
            Job.kind.in_(["detect", "ball", "track"]),
            Job.status.in_(ACTIVE_STATUSES),
        )
        .limit(1)
    )
    if busy is not None:
        raise AlreadyProcessing(video_id)


def claim_next_job(db: Session) -> Job | None:
    """Atomically claim the next runnable job, preferring proxy jobs over GPU jobs.

    A search for players comes right after them: it takes a minute and the owner waits for it.
    Then the statistics after a correction, or they would wait hours behind a whole match.
    DE: Eine Spielersuche folgt direkt danach: sie dauert eine Minute und der Besitzer wartet.
    Dann die Statistik nach einer Korrektur, sonst wartete sie Stunden hinter einem Match.
    """
    job = db.scalar(
        select(Job)
        .where(Job.status == "queued", Job.kind.in_(("proxy", STARTERS_KIND)))
        .order_by(Job.kind != "proxy", Job.created_at)
        .limit(1)
    )
    if job is None:
        for candidate in db.scalars(
            select(Job)
            .where(Job.status == "queued", Job.kind != "proxy")
            .order_by(Job.kind.not_in(RECOMPUTE_KINDS), Job.created_at)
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
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    enqueue_process_all(db, user, [video_id], preset)
    return video_id


def enqueue_process_all(db: Session, user: User, video_ids: list[str], preset: str) -> None:
    """Enqueue the whole chain for each video, one video after the other: all or none.

    The queue runs the oldest job first, so a video is finished before the next one starts,
    and a video that fails stops only its own chain. The caller has checked the owner.
    DE: Die ganze Kette je Video anlegen, ein Video nach dem anderen: alle oder keines. Ein
    Video wird fertig, bevor das nächste beginnt; ein Fehler stoppt nur die eigene Kette.
    """
    for video_id in video_ids:
        _check_not_processing(db, video_id)
    base = utcnow()
    for place, video_id in enumerate(video_ids):
        for index, kind in enumerate(PROCESSING_KINDS):
            db.add(
                Job(
                    owner_id=user.id,
                    video_id=video_id,
                    kind=kind,
                    preset=preset if kind in ("detect", "ball", "track") else None,
                    created_at=base + timedelta(milliseconds=place, microseconds=index),
                )
            )
    db.commit()


def enqueue_ball(db: Session, user: User, video_id: str, preset: str) -> None | str:
    """Enqueue only the ball pass + stats for an already processed video.

    Lets the owner add the ball to old videos without re-detecting players.
    DE: Nur Ball-Durchlauf + Statistik für ein bereits verarbeitetes Video anlegen.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    _check_not_processing(db, video_id)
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


def add_stats_job(db: Session, storage: Storage, video: Video) -> None:
    """Bring the statistics in line after a correction that moves no player (no commit).

    A stats step that still waits reads everything when it starts and covers this one too.
    DE: Statistik nach einer Korrektur angleichen, die keinen Spieler bewegt. Ein noch
    wartender Statistikschritt liest alles erst beim Start und deckt sie mit ab.
    """
    if not storage.exists(f"{video.storage_dir}/positions.parquet"):
        return
    waiting = db.scalar(
        select(Job.id)
        .where(Job.video_id == video.id, Job.kind == "stats", Job.status == "queued")
        .limit(1)
    )
    if waiting is None:
        db.add(Job(owner_id=video.owner_id, video_id=video.id, kind="stats", status="queued"))
