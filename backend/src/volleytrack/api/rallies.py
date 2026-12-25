"""Rallies CRUD endpoints (SPEC §6).

DE: Rally-CRUD-Endpunkte (SPEC §6).
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import rallies as rallies_service

router = APIRouter(tags=["rallies"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


class RallyCreate(BaseModel):
    frame_start: int = Field(ge=0)
    frame_end: int
    # Who won it, if known already (DE: wer ihn gewann, falls schon bekannt).
    point_team_id: str | None = None


class RallyUpdate(BaseModel):
    frame_start: int | None = Field(default=None, ge=0)
    frame_end: int | None = None
    # Explicit null clears the winner / server / override (SPEC §5.8a).
    # DE: Explizites null löscht Gewinner / Aufschlag / Satzbeginn.
    point_team_id: str | None = None
    point_source: Literal["manual", "auto"] | None = None
    serving_team_id: str | None = None
    set_start: bool | None = None


def _out(rally, hints: dict | None = None) -> dict:
    return {
        "ball": (hints or {}).get(rally.id),
        "id": rally.id,
        "video_id": rally.video_id,
        "frame_start": rally.frame_start,
        "frame_end": rally.frame_end,
        "source": rally.source,
        "serving_team_id": rally.serving_team_id,
        "serving_source": rally.serving_source,
        "point_team_id": rally.point_team_id,
        "point_source": rally.point_source,
        "set_start": rally.set_start,
    }


@router.get("/videos/{video_id}/rallies")
def list_rallies(video_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    rallies = rallies_service.list_rallies(db, user, video_id)
    if rallies is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    hints = rallies_service.ball_hints(db, user, storage, video_id)
    return [_out(r, hints) for r in rallies]


@router.post("/videos/{video_id}/rallies", status_code=status.HTTP_201_CREATED)
def create_rally(
    video_id: str, payload: RallyCreate, db: Db, user: CurrentUser, storage: StorageDep
):
    try:
        rally = rallies_service.create_rally(
            db,
            user,
            storage,
            video_id=video_id,
            frame_start=payload.frame_start,
            frame_end=payload.frame_end,
            point_team_id=payload.point_team_id,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if rally is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return _out(rally)


@router.patch("/rallies/{rally_id}")
def update_rally(
    rally_id: str, payload: RallyUpdate, db: Db, user: CurrentUser, storage: StorageDep
):
    fields = payload.model_dump(exclude_unset=True)
    for key in ("frame_start", "frame_end"):
        if key in fields and fields[key] is None:
            fields.pop(key)
    try:
        rally = rallies_service.update_rally(db, user, storage, rally_id, **fields)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if rally is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "rally not found")
    return _out(rally)


@router.delete("/rallies/{rally_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_rally(rally_id: str, db: Db, user: CurrentUser, storage: StorageDep) -> None:
    if not rallies_service.delete_rally(db, user, storage, rally_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "rally not found")
