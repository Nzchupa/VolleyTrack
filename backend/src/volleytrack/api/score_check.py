"""Endpoints for the check against the real score (SPEC §5.8d, §6).

DE: Endpunkte für den Abgleich mit dem echten Spielstand.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import score_check as score_check_service

router = APIRouter(tags=["score-check"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


class RealScore(BaseModel):
    # Points of team A and B per set (DE: Punkte von Team A und B je Satz).
    sets: list[tuple[int, int]]


@router.get("/events/{event_id}/score-check")
def score_check(event_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    data = score_check_service.event_check(db, user, storage, event_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.put("/events/{event_id}/score-check")
def save_real_score(event_id: str, body: RealScore, db: Db, user: CurrentUser, storage: StorageDep):
    try:
        saved = score_check_service.save_real(db, user, event_id, body.sets)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if not saved:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return score_check_service.event_check(db, user, storage, event_id)


@router.post("/events/{event_id}/score-check/set-starts")
def apply_set_starts(event_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    if not score_check_service.apply_set_starts(db, user, storage, event_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return score_check_service.event_check(db, user, storage, event_id)
