"""Endpoints for the actions of the players (SPEC §5.9a, §6).

DE: Endpunkte für die Aktionen der Spieler.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import ActionTag, User
from volleytrack.db.session import get_db
from volleytrack.services import actions as actions_service
from volleytrack.services import defence as defence_service
from volleytrack.services import shots as shots_service

router = APIRouter(tags=["actions"])

Db = Annotated[Session, Depends(get_db)]
StorageDep = Annotated[Storage, Depends(get_storage)]
CurrentUser = Annotated[User, Depends(get_current_user)]


class ActionIn(BaseModel):
    frame_idx: int = Field(ge=0)
    kind: actions_service.ActionKind
    team_id: str
    # Null = the team did it, the player is not known.
    # DE: Null = das Team war es, der Spieler ist nicht bekannt.
    number: int | None = Field(default=None, ge=1, le=99)


def _tag_out(tag: ActionTag) -> dict:
    return {
        "id": tag.id,
        "video_id": tag.video_id,
        "frame_idx": tag.frame_idx,
        "kind": tag.kind,
        "team_id": tag.team_id,
        "number": tag.number,
        "source": "manual",
    }


@router.get("/videos/{video_id}/actions")
def list_actions(video_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    actions = actions_service.list_actions(db, user, storage, video_id)
    if actions is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return [asdict(action) for action in actions]


@router.post("/videos/{video_id}/actions", status_code=status.HTTP_201_CREATED)
def create_action(video_id: str, body: ActionIn, db: Db, user: CurrentUser):
    try:
        tag = actions_service.create_tag(db, user, video_id=video_id, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if tag is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video or team not found")
    return _tag_out(tag)


@router.delete("/actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_action(action_id: str, db: Db, user: CurrentUser) -> None:
    if not actions_service.delete_tag(db, user, action_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "action not found")


@router.get("/events/{event_id}/actions")
def event_actions(
    event_id: str,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    set_no: int | None = None,
    rally_id: str | None = None,
):
    """Counts per player: whole event, or only one set or rally.

    DE: Anzahlen je Spieler: ganzes Event oder nur ein Satz oder Ballwechsel.
    """
    data = actions_service.event_actions(
        db, user, event_id, storage, set_no=set_no, rally_id=rally_id
    )
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.get("/events/{event_id}/shots")
def event_shots(
    event_id: str,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    set_no: int | None = None,
    rally_id: str | None = None,
):
    """Where serves and attacks went, and how good the receptions were.

    DE: Wohin Aufschläge und Angriffe gingen und wie gut die Annahmen waren.
    """
    data = shots_service.event_shots(db, user, event_id, storage, set_no=set_no, rally_id=rally_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.get("/events/{event_id}/defence")
def event_defence(
    event_id: str,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    set_no: int | None = None,
    rally_id: str | None = None,
):
    """Where the ball came down on each team's half, who stood there, and what was held.

    DE: Wo der Ball auf der Hälfte jedes Teams aufkam, wer dort stand und was gehalten wurde.
    """
    data = defence_service.event_defence(
        db, user, event_id, storage, set_no=set_no, rally_id=rally_id
    )
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data
