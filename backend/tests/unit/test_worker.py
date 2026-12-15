"""Tests for the worker job loop (claim, stuck recovery, cancel/retry).

DE: Tests für den Worker-Job-Loop (Claim, Stuck-Recovery, Cancel/Retry).
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from volleytrack.db.models import Base, Event, Job, User, Video
from volleytrack.services import jobs as jobs_service
from volleytrack.worker.loop import run_worker


class FakeProcessor:
    def __init__(self) -> None:
        self.processed: list[str] = []

    def process(self, db, job) -> None:
        self.processed.append(job.kind)
        job.status = "done"
        db.commit()


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'w.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    make_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    session = make_session()
    user = User(username="local", role="admin")
    session.add(user)
    session.commit()
    event = Event(owner_id=user.id, kind="match", title="e")
    session.add(event)
    session.commit()
    video = Video(owner_id=user.id, event_id=event.id, original_filename="x.mp4", storage_dir="x")
    session.add(video)
    session.commit()
    session.close()
    return make_session


def _add_job(factory, kind: str, status: str = "queued") -> str:
    session = factory()
    video = session.scalar(select(Video))
    job = Job(owner_id=video.owner_id, video_id=video.id, kind=kind, status=status)
    session.add(job)
    session.commit()
    job_id = job.id
    session.close()
    return job_id


def test_run_worker_processes_oldest_job_once(factory) -> None:
    _add_job(factory, "detect")
    _add_job(factory, "track")

    processor = FakeProcessor()
    run_worker(processor, once=True, session_factory=factory)
    assert processor.processed == ["detect"]


def test_recover_stuck_jobs(factory) -> None:
    job_id = _add_job(factory, "detect", status="running")

    session = factory()
    assert jobs_service.recover_stuck_jobs(session) == 1
    assert session.get(Job, job_id).status == "queued"
    session.close()


def test_cancel_and_retry_job(factory) -> None:
    job_id = _add_job(factory, "detect")

    session = factory()
    assert (
        jobs_service.cancel_job(session, session.scalar(select(User)), job_id).status == "cancelled"
    )
    assert jobs_service.retry_job(session, session.scalar(select(User)), job_id).status == "queued"
    session.close()


def test_chain_ordering(factory) -> None:
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    session.close()

    session = factory()
    first = jobs_service.claim_next_job(session)
    assert first.kind == "detect"
    assert jobs_service.claim_next_job(session) is None  # track not ready until detect done

    first.status = "done"
    session.commit()
    second = jobs_service.claim_next_job(session)
    assert second.kind == "track"
    session.close()


def test_proxy_jobs_preferred(factory) -> None:
    session = factory()
    video = session.scalar(select(Video))
    session.add(Job(owner_id=video.owner_id, video_id=video.id, kind="proxy", status="queued"))
    session.add(Job(owner_id=video.owner_id, video_id=video.id, kind="detect", status="queued"))
    session.commit()
    session.close()

    session = factory()
    job = jobs_service.claim_next_job(session)
    assert job.kind == "proxy"
    session.close()


def test_failure_cancels_downstream_and_retry(factory) -> None:
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    session.close()

    session = factory()
    user = session.scalar(select(User))
    detect = session.scalar(select(Job).where(Job.kind == "detect"))
    detect.status = "failed"
    jobs_service.cancel_downstream(session, detect)
    session.commit()

    track = session.scalar(select(Job).where(Job.kind == "track"))
    assert track.status == "cancelled"
    assert track.error == "upstream failed"

    jobs_service.retry_job(session, user, detect.id)
    session.refresh(track)
    assert track.status == "queued"
    session.close()
