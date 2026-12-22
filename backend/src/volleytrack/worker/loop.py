"""Worker job loop (SPEC §7).

DE: Worker-Job-Loop (SPEC §7).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from sqlalchemy.orm import Session

from volleytrack.db.session import get_session_factory
from volleytrack.services import jobs as jobs_service
from volleytrack.worker.processor import Processor

logger = logging.getLogger("volleytrack.worker")


def run_worker(
    processor: Processor,
    *,
    poll_interval: float = 1.0,
    once: bool = False,
    session_factory: Callable[[], Session] | None = None,
) -> None:
    """Run the job loop. ``once=True`` processes at most one job (used by tests)."""
    factory = session_factory or get_session_factory()

    # On start, reset jobs stuck in 'running' so they resume from their checkpoints.
    session = factory()
    try:
        recovered = jobs_service.recover_stuck_jobs(session)
        if recovered:
            logger.info("recovered %d stuck job(s)", recovered)
    finally:
        session.close()

    while True:
        session = factory()
        try:
            job = jobs_service.claim_next_job(session)
            if job is None:
                processor.maintain(session)
                if once:
                    break
                time.sleep(poll_interval)
                continue
            logger.info("processing job %s (%s)", job.id, job.kind)
            processor.process(session, job)
            processor.maintain(session)
        except Exception:  # noqa: BLE001 - one broken job must not stop the worker
            logger.exception("worker loop error")
            session.rollback()
            time.sleep(poll_interval)  # a lasting error must not spin and flood the log
        finally:
            session.close()
        if once:
            break
