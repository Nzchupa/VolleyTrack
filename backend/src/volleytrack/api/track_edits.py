"""Track edit endpoints (SPEC §6).

DE: Track-Edit-Endpunkte (SPEC §6).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import track_edits as edits_service

router = APIRouter(tags=["track-edits"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


class TrackEditCreate(BaseModel):
    op: str
    payload: dict


@router.post("/videos/{video_id}/track-edits", status_code=status.HTTP_201_CREATED)
def add_edit(video_id: str, payload: TrackEditCreate, db: Db, user: CurrentUser):
    if payload.op == "assign":
        track = edits_service.assign_track(
            db,
            user,
            video_id=video_id,
            track_no=payload.payload["track_no"],
            team_id=payload.payload["team_id"],
            number=payload.payload["number"],
        )
        if track is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "video or track not found")
        return {"op": "assign", "track_no": track.track_no, "player_id": track.player_id}

    edit = edits_service.add_edit(
        db, user, video_id=video_id, op=payload.op, payload=payload.payload
    )
    if edit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return {"id": edit.id, "op": edit.op, "undone": edit.undone}


@router.post("/track-edits/{edit_id}/undo")
def undo_edit(edit_id: str, db: Db, user: CurrentUser):
    edit = edits_service.undo_edit(db, user, edit_id)
    if edit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "edit not found")
    return {"id": edit.id, "op": edit.op, "undone": edit.undone}
