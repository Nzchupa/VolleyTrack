"""Endpoints for checking doubtful rallies (SPEC §5.9g, §6).

DE: Endpunkte zum Prüfen unsicherer Ballwechsel.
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
from volleytrack.services import review as review_service

router = APIRouter(tags=["review"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


class ReviewIn(BaseModel):
    verdict: review_service.Verdict
    # Only with the verdict "point" (DE: nur beim Urteil „point“).
    point_team_id: str | None = None
    actions_checked: bool = False


@router.get("/events/{event_id}/review")
def event_review(event_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    data = review_service.event_review(db, user, storage, event_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.put("/rallies/{rally_id}/review")
def answer(rally_id: str, body: ReviewIn, db: Db, user: CurrentUser, storage: StorageDep):
    try:
        review = review_service.answer(db, user, storage, rally_id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "rally not found")
    return {
        "rally_id": review.rally_id,
        "verdict": review.verdict,
        "actions_checked": review.actions_checked,
    }


@router.delete("/rallies/{rally_id}/review", status_code=status.HTTP_204_NO_CONTENT)
def take_back(rally_id: str, db: Db, user: CurrentUser, storage: StorageDep) -> None:
    if not review_service.take_back(db, user, storage, rally_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "review not found")
