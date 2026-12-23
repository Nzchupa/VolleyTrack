"""Jobs endpoints and the /ws/jobs progress websocket (SPEC §6–§7).

DE: Job-Endpunkte und das /ws/jobs-Fortschritts-WebSocket (SPEC §6–§7).
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect, status
from sqlalchemy.orm import Session

from volleytrack.api import schemas
from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db, get_session_factory
from volleytrack.services import jobs as jobs_service

router = APIRouter(tags=["jobs"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


def _job_list(db: Session, user: User, *, status: str | None = None) -> list[schemas.JobOut]:
    """Jobs with the names of their event and video (DE: Jobs mit Event- und Videonamen)."""
    return [
        schemas.JobOut.model_validate(job).model_copy(
            update={"event_id": event_id, "event_title": event_title, "video_name": video_name}
        )
        for job, event_id, event_title, video_name in jobs_service.list_jobs_with_names(
            db, user, status=status
        )
    ]


@router.get("/jobs", response_model=list[schemas.JobOut])
def list_jobs(db: Db, user: CurrentUser, status: str | None = None) -> list[schemas.JobOut]:
    return _job_list(db, user, status=status)


@router.get("/jobs/{job_id}", response_model=schemas.JobOut)
def get_job(job_id: str, db: Db, user: CurrentUser):
    job = jobs_service.get_job(db, user, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    return job


@router.post("/jobs/{job_id}/cancel", response_model=schemas.JobOut)
def cancel_job(job_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    job = jobs_service.cancel_job(db, user, job_id, storage)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    return job


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(job_id: str, db: Db, user: CurrentUser, storage: StorageDep) -> None:
    result = jobs_service.delete_job(db, user, job_id, storage)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    if result is False:
        raise HTTPException(status.HTTP_409_CONFLICT, "cancel the job before removing it")


@router.post("/jobs/clear-finished")
def clear_finished_jobs(db: Db, user: CurrentUser) -> dict:
    return {"removed": jobs_service.clear_finished_jobs(db, user)}


@router.post("/jobs/{job_id}/retry", response_model=schemas.JobOut)
def retry_job(job_id: str, db: Db, user: CurrentUser):
    job = jobs_service.retry_job(db, user, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "job not found")
    return job


@router.websocket("/ws/jobs")
async def ws_jobs(websocket: WebSocket, user: CurrentUser) -> None:
    await websocket.accept()
    try:
        while True:
            session = get_session_factory()()
            try:
                payload = [job.model_dump() for job in _job_list(session, user)]
                await websocket.send_json(payload)
            finally:
                session.close()
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        pass
