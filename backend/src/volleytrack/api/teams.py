"""Teams and players endpoints (SPEC §6).

DE: Endpunkte für Teams und Spieler (SPEC §6).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from volleytrack.api import schemas
from volleytrack.core.auth import get_current_user
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import teams as teams_service

router = APIRouter(tags=["teams"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]


@router.get("/teams", response_model=list[schemas.TeamOut])
def list_teams(db: Db, user: CurrentUser) -> list:
    return teams_service.list_teams(db, user)


@router.post("/teams", response_model=schemas.TeamOut, status_code=status.HTTP_201_CREATED)
def create_team(payload: schemas.TeamCreate, db: Db, user: CurrentUser):
    return teams_service.create_team(db, user, **payload.model_dump())


@router.get("/teams/{team_id}", response_model=schemas.TeamOut)
def get_team(team_id: str, db: Db, user: CurrentUser):
    team = teams_service.get_team(db, user, team_id)
    if team is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "team not found")
    return team


@router.patch("/teams/{team_id}", response_model=schemas.TeamOut)
def update_team(team_id: str, payload: schemas.TeamUpdate, db: Db, user: CurrentUser):
    team = teams_service.update_team(db, user, team_id, **payload.model_dump(exclude_unset=True))
    if team is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "team not found")
    return team


@router.delete("/teams/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_team(team_id: str, db: Db, user: CurrentUser) -> None:
    if not teams_service.delete_team(db, user, team_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "team not found")


@router.get("/teams/{team_id}/players", response_model=list[schemas.PlayerOut])
def list_players(team_id: str, db: Db, user: CurrentUser) -> list:
    players = teams_service.list_players(db, user, team_id)
    if players is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "team not found")
    return players


@router.post(
    "/teams/{team_id}/players",
    response_model=schemas.PlayerOut,
    status_code=status.HTTP_201_CREATED,
)
def create_player(team_id: str, payload: schemas.PlayerCreate, db: Db, user: CurrentUser):
    try:
        player = teams_service.create_player(db, user, team_id, payload.number)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if player is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "team not found")
    return player


@router.delete("/players/{player_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_player(player_id: str, db: Db, user: CurrentUser) -> None:
    if not teams_service.delete_player(db, user, player_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "player not found")
