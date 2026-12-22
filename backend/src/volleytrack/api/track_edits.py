"""Track edit endpoints (SPEC §6).

DE: Track-Edit-Endpunkte (SPEC §6).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import TrackEdit, User
from volleytrack.db.session import get_db
from volleytrack.services import identities as identities_service
from volleytrack.services import track_edits as edits_service

router = APIRouter(tags=["track-edits"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


class TrackEditCreate(BaseModel):
    op: str
    payload: dict


def _out(edit: TrackEdit) -> dict:
    return {"id": edit.id, "op": edit.op, "payload": edit.payload, "undone": edit.undone}


@router.post("/videos/{video_id}/track-edits", status_code=status.HTTP_201_CREATED)
def add_edit(
    video_id: str, payload: TrackEditCreate, db: Db, user: CurrentUser, storage: StorageDep
):
    try:
        if payload.op == "assign_slot":
            # Number for a whole stitched slot (e.g. "A3"); ``from_frame`` = substitution.
            # DE: Nummer für einen ganzen Slot; ``from_frame`` = Auswechslung.
            from_frame = payload.payload.get("from_frame")
            assigned = identities_service.assign_slot(
                db,
                user,
                video_id=video_id,
                identity=str(payload.payload["identity"]),
                team_id=payload.payload["team_id"],
                number=int(payload.payload["number"]),
                from_frame=int(from_frame) if from_frame is not None else None,
                storage=storage,
            )
            if assigned is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "video, team or track not found")
            return {"op": "assign_slot", "track_nos": assigned}

        if payload.op == "identity":
            edit = edits_service.set_identity(
                db,
                user,
                storage,
                video_id=video_id,
                track_no=int(payload.payload["track_no"]),
                identity=str(payload.payload["identity"]),
            )
            if edit is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "video or track not found")
            return _out(edit)

        if payload.op == "assign":
            track_no = int(payload.payload["track_no"])
            assigned = edits_service.assign_tracks(
                db,
                user,
                storage,
                video_id=video_id,
                track_nos=[track_no],
                team_id=payload.payload["team_id"],
                number=int(payload.payload["number"]),
            )
            if assigned is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "video, team or track not found")
            return {"op": "assign", "track_no": track_no}

        if payload.op == "merge":
            edit = edits_service.merge_tracks(
                db,
                user,
                storage,
                video_id=video_id,
                track_nos=[int(no) for no in payload.payload["track_nos"]],
            )
        elif payload.op == "split":
            edit = edits_service.split_track(
                db,
                user,
                storage,
                video_id=video_id,
                track_no=int(payload.payload["track_no"]),
                frame_idx=int(payload.payload["frame_idx"]),
            )
        elif payload.op in ("delete", "restore"):
            edit = edits_service.hide_or_restore(
                db,
                user,
                storage,
                video_id=video_id,
                track_no=int(payload.payload["track_no"]),
                hide=payload.op == "delete",
            )
        else:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown edit")
        if edit is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "video or track not found")
        return _out(edit)
    except (KeyError, TypeError) as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, f"bad edit payload: {exc}"
        ) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.get("/videos/{video_id}/track-edits")
def list_edits(video_id: str, db: Db, user: CurrentUser):
    """Edits that can still be undone, oldest first."""
    edits = edits_service.list_edits(db, user, video_id)
    if edits is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return [_out(edit) for edit in edits]


@router.post("/videos/{video_id}/track-edits/undo-last")
def undo_last(video_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    edit = edits_service.undo_last(db, user, storage, video_id)
    if edit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "nothing to undo")
    return _out(edit)


@router.post("/track-edits/{edit_id}/undo")
def undo_edit(edit_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    edit = edits_service.undo_edit(db, user, storage, edit_id)
    if edit is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "edit not found")
    return _out(edit)
