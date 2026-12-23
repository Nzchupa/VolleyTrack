"""Events endpoints (SPEC §6).

DE: Event-Endpunkte (SPEC §6).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from volleytrack.api import schemas
from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import events as events_service

router = APIRouter(tags=["events"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


@router.get("/events", response_model=list[schemas.EventOut])
def list_events(
    db: Db,
    user: CurrentUser,
    kind: Annotated[str | None, Query()] = None,
    q: Annotated[str | None, Query()] = None,
    from_date: Annotated[date | None, Query(alias="from")] = None,
    to_date: Annotated[date | None, Query(alias="to")] = None,
) -> list:
    events = events_service.list_events(
        db, user, kind=kind, query=q, from_date=from_date, to_date=to_date
    )
    counts = events_service.video_counts(db, user)
    return [
        schemas.EventOut.model_validate(event).model_copy(
            update={"video_counts": counts.get(event.id, {})}
        )
        for event in events
    ]


@router.post("/events", response_model=schemas.EventOut, status_code=status.HTTP_201_CREATED)
def create_event(payload: schemas.EventCreate, db: Db, user: CurrentUser):
    try:
        return events_service.create_event(db, user, **payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


@router.get("/events/{event_id}", response_model=schemas.EventOut)
def get_event(event_id: str, db: Db, user: CurrentUser):
    event = events_service.get_event(db, user, event_id)
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return event


@router.patch("/events/{event_id}", response_model=schemas.EventOut)
def update_event(event_id: str, payload: schemas.EventUpdate, db: Db, user: CurrentUser):
    try:
        event = events_service.update_event(
            db, user, event_id, **payload.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if event is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return event


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_event(event_id: str, db: Db, user: CurrentUser, storage: StorageDep) -> None:
    if not events_service.delete_event(db, user, storage, event_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
