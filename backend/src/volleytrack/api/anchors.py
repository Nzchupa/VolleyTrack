"""Player anchor endpoints: players clicked on the calibration frame (SPEC §5.6c, §6).

DE: Endpunkte für Spieler-Anker (auf dem Kalibrier-Frame angeklickte Spieler).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import anchors as anchors_service
from volleytrack.services import starters as starters_service

router = APIRouter(tags=["anchors"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


class AnchorIn(BaseModel):
    x_px: float
    y_px: float
    # Empty = team of the side of the net the click is on.
    # DE: Leer = Team der Netzseite, auf der der Klick liegt.
    team_id: str | None = None
    number: int | None = Field(default=None, ge=1, le=99)
    libero: bool = False


class AnchorsIn(BaseModel):
    anchors: list[AnchorIn]


@router.get("/videos/{video_id}/anchors")
def list_anchors(video_id: str, db: Db, user: CurrentUser):
    anchors = anchors_service.list_anchors(db, user, video_id)
    if anchors is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return anchors


@router.put("/videos/{video_id}/anchors/{frame_idx}")
def save_anchors(
    video_id: str,
    frame_idx: int,
    body: AnchorsIn,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
):
    if frame_idx < 0:
        raise HTTPException(422, "frame_idx must be >= 0")
    try:
        saved = anchors_service.save_anchors(
            db,
            user,
            storage,
            video_id=video_id,
            frame_idx=frame_idx,
            anchors=[a.model_dump() for a in body.anchors],
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if saved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return saved


@router.get("/videos/{video_id}/anchors/{frame_idx}/suggestions")
def get_suggestions(video_id: str, frame_idx: int, db: Db, user: CurrentUser, storage: StorageDep):
    found = starters_service.get_suggestions(db, user, storage, video_id, frame_idx)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return found


@router.post("/videos/{video_id}/anchors/{frame_idx}/suggestions")
def request_suggestions(
    video_id: str, frame_idx: int, db: Db, user: CurrentUser, storage: StorageDep
):
    if frame_idx < 0:
        raise HTTPException(422, "frame_idx must be >= 0")
    try:
        found = starters_service.request_suggestions(db, user, storage, video_id, frame_idx)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return found


@router.delete("/videos/{video_id}/anchors/{frame_idx}", status_code=status.HTTP_204_NO_CONTENT)
def delete_anchors(video_id: str, frame_idx: int, db: Db, user: CurrentUser, storage: StorageDep):
    if anchors_service.delete_anchors(db, user, storage, video_id, frame_idx) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
