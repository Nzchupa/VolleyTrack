"""Statistics and Excel export endpoints (SPEC §6, §5.11).

DE: Statistik- und Excel-Export-Endpunkte (SPEC §6, §5.11).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import export as export_service
from volleytrack.services import score as score_service
from volleytrack.services import stats as stats_service

router = APIRouter(tags=["stats"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


@router.get("/events/{event_id}/stats")
def event_stats(
    event_id: str, db: Db, user: CurrentUser, storage: StorageDep, include_unreliable: bool = False
):
    data = stats_service.event_stats(db, user, storage, event_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.get("/events/{event_id}/heatmap")
def player_heatmap(event_id: str, key: str, db: Db, user: CurrentUser, storage: StorageDep):
    """Heatmap of the player ``key`` of the event stats, over all videos of the event."""
    data = stats_service.player_heatmap(db, user, storage, event_id, key)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no positions for this player")
    return {"heatmap": data}


@router.get("/events/{event_id}/score")
def event_score(event_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    """Score per rally and per set, derived from rally point winners (SPEC §5.8a).

    DE: Spielstand je Ballwechsel und Satz aus den Punktgewinnern.
    """
    data = score_service.event_score(db, user, event_id, storage)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.get("/players/{player_id}/stats")
def player_stats(
    player_id: str,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    event_ids: Annotated[list[str] | None, Query()] = None,
):
    return stats_service.player_stats(db, user, storage, player_id, event_ids)


@router.get("/compare")
def compare(
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    team_id: str | None = None,
    event_ids: Annotated[list[str] | None, Query()] = None,
):
    return stats_service.compare(db, user, storage, team_id, event_ids)


@router.get("/events/{event_id}/export.xlsx")
def export_xlsx(event_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    data = export_service.export_event_xlsx(db, user, storage, event_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="event_{event_id}.xlsx"'},
    )
