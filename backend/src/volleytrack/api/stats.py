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
from volleytrack.services import measures as measures_service
from volleytrack.services import oncourt as oncourt_service
from volleytrack.services import profile as profile_service
from volleytrack.services import report as report_service
from volleytrack.services import score as score_service
from volleytrack.services import scout as scout_service
from volleytrack.services import stats as stats_service

router = APIRouter(tags=["stats"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


@router.get("/events/{event_id}/stats")
def event_stats(
    event_id: str,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    include_unreliable: bool = False,
    set_no: int | None = None,
    rally_id: str | None = None,
):
    """Numbers of the players: whole event, or only one set or rally.

    DE: Werte der Spieler: ganzes Event oder nur ein Satz oder Ballwechsel.
    """
    try:
        data = stats_service.event_stats(
            db, user, storage, event_id, set_no=set_no, rally_id=rally_id
        )
    except stats_service.UnknownScopeError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.get("/events/{event_id}/measures")
def event_measures(
    event_id: str,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    set_no: int | None = None,
    rally_id: str | None = None,
):
    """Estimated jump heights and serve speeds per player (SPEC §5.9c).

    DE: Geschätzte Sprunghöhen und Aufschlagtempo je Spieler.
    """
    data = measures_service.event_measures(
        db, user, storage, event_id, set_no=set_no, rally_id=rally_id
    )
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.get("/events/{event_id}/on-court")
def event_lineups(event_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    """Who was on the court in every rally, and who won it (SPEC §5.9i).

    DE: Wer in jedem Ballwechsel auf dem Feld stand und wer ihn gewann.
    """
    data = oncourt_service.event_lineups(db, user, storage, event_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return data


@router.get("/events/{event_id}/heatmap")
def player_heatmap(
    event_id: str,
    key: str,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    set_no: int | None = None,
    rally_id: str | None = None,
):
    """Heatmap of the player ``key`` of the event stats, over all videos of the event."""
    try:
        data = stats_service.player_heatmap(
            db, user, storage, event_id, key, set_no=set_no, rally_id=rally_id
        )
    except stats_service.UnknownScopeError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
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


@router.get("/teams/{team_id}/numbers/{number}/profile")
def player_profile(team_id: str, number: int, db: Db, user: CurrentUser, storage: StorageDep):
    """One player from event to event (DE: ein Spieler von Event zu Event)."""
    data = profile_service.player_profile(db, user, storage, team_id, number)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "team not found")
    return data


@router.get("/teams/{team_id}/scout")
def team_scout(team_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    """How a team plays, over all its events (DE: wie ein Team spielt, über alle Events)."""
    data = scout_service.team_scout(db, user, storage, team_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "team not found")
    return data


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


@router.get("/events/{event_id}/report.pdf")
def report_pdf(event_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    """Two pages for the coach (DE: zwei Seiten für den Trainer)."""
    data = report_service.event_report_pdf(db, user, storage, event_id)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="report_{event_id}.pdf"'},
    )
