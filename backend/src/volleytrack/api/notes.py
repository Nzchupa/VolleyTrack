"""Notes on moments and videos cut from selected rallies (SPEC §5.9b, §5.12a).

DE: Notizen zu Momenten und Videos aus ausgewählten Ballwechseln.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import Note, User
from volleytrack.db.session import get_db
from volleytrack.services import highlights as highlights_service
from volleytrack.services import notes as notes_service
from volleytrack.services import reels as reels_service
from volleytrack.services.video_export import ExportError

router = APIRouter(tags=["notes"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]
NoteText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class NoteCreate(BaseModel):
    frame_idx: int = Field(ge=0)
    text: NoteText


class NoteUpdate(BaseModel):
    text: NoteText


class ReelCreate(BaseModel):
    rally_ids: list[str] = Field(default=[], max_length=1000)
    # Notes outside of every rally become clips of their own.
    # DE: Notizen außerhalb jedes Ballwechsels werden eigene Ausschnitte.
    note_ids: list[str] = Field(default=[], max_length=1000)
    # Actions of the players, as listed by ``/highlights``; each becomes a short clip.
    # DE: Aktionen der Spieler aus ``/highlights``; jede wird ein kurzer Ausschnitt.
    action_ids: list[str] = Field(default=[], max_length=2000)
    captions: bool = True
    overlay: Literal["boxes", "skeletons", "both", "none"] = "none"
    labels: bool = False
    minimap: bool = False
    ball: bool = False
    resolution: Literal["source", "720", "480"] = "720"


def _out(note: Note) -> dict:
    return {
        "id": note.id,
        "video_id": note.video_id,
        "frame_idx": note.frame_idx,
        "text": note.text,
    }


@router.get("/events/{event_id}/notes")
def event_notes(event_id: str, db: Db, user: CurrentUser) -> list[dict]:
    notes = notes_service.event_notes(db, user, event_id)
    if notes is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return notes


@router.post("/videos/{video_id}/notes", status_code=status.HTTP_201_CREATED)
def create_note(video_id: str, body: NoteCreate, db: Db, user: CurrentUser) -> dict:
    try:
        note = notes_service.create_note(db, user, video_id=video_id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if note is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return _out(note)


@router.patch("/notes/{note_id}")
def update_note(note_id: str, body: NoteUpdate, db: Db, user: CurrentUser) -> dict:
    note = notes_service.update_note(db, user, note_id, body.text)
    if note is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "note not found")
    return _out(note)


@router.delete("/notes/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(note_id: str, db: Db, user: CurrentUser) -> None:
    if not notes_service.delete_note(db, user, note_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "note not found")


@router.get("/events/{event_id}/highlights")
def highlights(event_id: str, db: Db, user: CurrentUser, storage: StorageDep) -> dict:
    """How worth seeing every rally is, and all actions a reel can be cut from (§5.12b).

    DE: Wie sehenswert jeder Ballwechsel ist, und alle Aktionen für einen Zusammenschnitt.
    """
    data = highlights_service.event_highlights(db, user, storage, event_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.get("/events/{event_id}/reels")
def list_reels(event_id: str, db: Db, user: CurrentUser, storage: StorageDep) -> list[dict]:
    reels = reels_service.list_reels(db, user, storage, event_id)
    if reels is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return reels


@router.post("/events/{event_id}/reels", status_code=status.HTTP_201_CREATED)
def create_reel(
    event_id: str, body: ReelCreate, db: Db, user: CurrentUser, storage: StorageDep
) -> dict:
    """Queue one MP4 of the selected rallies and moments; download it like an export.

    DE: Eine MP4 der gewählten Ballwechsel und Momente einreihen; Download wie beim Export.
    """
    try:
        reel = reels_service.create_reel(db, user, storage, event_id, **body.model_dump())
    except ExportError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if reel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return reel
