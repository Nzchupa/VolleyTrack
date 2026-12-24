"""Check and start all videos of an event at once (SPEC §5.0).

DE: Alle Videos eines Events auf einmal prüfen und starten (SPEC §5.0).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from volleytrack.api import schemas
from volleytrack.api.videos import ALREADY_PROCESSING, check_preset
from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import disk as disk_service
from volleytrack.services import jobs as jobs_service
from volleytrack.services import preflight as preflight_service

router = APIRouter(tags=["processing"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


@router.get("/disk")
def free_disk(user: CurrentUser, storage: StorageDep) -> dict:
    """Free space, asked before an upload (DE: freier Platz, vor einem Upload gefragt)."""
    return disk_service.free_space(storage)


@router.get("/events/{event_id}/preflight")
def preflight(
    event_id: str, db: Db, user: CurrentUser, storage: StorageDep, video_id: str | None = None
) -> dict:
    result = preflight_service.check_event(db, user, storage, event_id, video_id=video_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return result


@router.post("/events/{event_id}/process", status_code=status.HTTP_202_ACCEPTED)
def process_event(
    event_id: str,
    payload: schemas.ProcessEventRequest,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
) -> dict:
    """Queue the chosen videos of the event; they run one after another.

    DE: Die gewählten Videos des Events einreihen; sie laufen nacheinander.
    """
    check_preset(payload.preset)
    wanted = {
        item.video_id: preflight_service.Source(**item.calibration.model_dump())
        if item.calibration
        else None
        for item in payload.videos
    }
    try:
        queued = preflight_service.start_event(
            db, user, storage, event_id, preset=payload.preset, wanted=wanted
        )
    except preflight_service.CannotStart as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except jobs_service.AlreadyProcessing as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, ALREADY_PROCESSING) from exc
    if queued is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return {"queued": queued}
