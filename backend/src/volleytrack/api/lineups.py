"""Starting lineup endpoints (SPEC §5.6b, §6).

DE: Endpunkte für Startaufstellungen.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import Lineup, User
from volleytrack.db.session import get_db
from volleytrack.services import lineups as lineups_service

router = APIRouter(tags=["lineups"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


class LineupIn(BaseModel):
    team_id: str
    from_frame: int = Field(default=0, ge=0)
    # Zone "1"–"6" → jersey number; empty zones may be omitted or null.
    zones: dict[str, int | None]
    libero: int | None = Field(default=None, ge=1, le=99)
    # The lineup being edited; it goes away if team or start changed.
    # DE: Die bearbeitete Aufstellung; entfällt, wenn Team oder Start geändert wurden.
    replaces: str | None = None


def _out(lineup: Lineup) -> dict:
    return {
        "id": lineup.id,
        "video_id": lineup.video_id,
        "team_id": lineup.team_id,
        "from_frame": lineup.from_frame,
        "zones": lineup.zones,
        "libero": lineup.libero,
    }


@router.get("/videos/{video_id}/lineups")
def list_lineups(video_id: str, db: Db, user: CurrentUser):
    lineups = lineups_service.list_lineups(db, user, video_id)
    if lineups is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return [_out(lineup) for lineup in lineups]


@router.post("/videos/{video_id}/lineups", status_code=status.HTTP_201_CREATED)
def save_lineup(video_id: str, body: LineupIn, db: Db, user: CurrentUser, storage: StorageDep):
    try:
        saved = lineups_service.save_lineup(
            db,
            user,
            storage,
            video_id=video_id,
            team_id=body.team_id,
            from_frame=body.from_frame,
            zones=body.zones,
            libero=body.libero,
            replaces=body.replaces,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if saved is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video or team not found")
    lineup, applied = saved
    return {**_out(lineup), "applied": applied}


@router.post("/lineups/{lineup_id}/apply")
def apply_lineup(lineup_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    """Apply again, e.g. after re-processing gave new tracks.

    DE: Erneut anwenden, z. B. nach neuer Verarbeitung.
    """
    result = lineups_service.reapply(db, user, storage, lineup_id)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lineup not found")
    lineup, applied = result
    return {**_out(lineup), "applied": applied}


@router.delete("/lineups/{lineup_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_lineup(lineup_id: str, db: Db, user: CurrentUser) -> Response:
    if not lineups_service.delete_lineup(db, user, lineup_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "lineup not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
