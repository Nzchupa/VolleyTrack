"""Team and player services (thin orchestration over repositories).

DE: Team- und Spieler-Services (dünne Orchestrierung über Repositories).
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from volleytrack.db.models import Player, Team, User
from volleytrack.db.repositories import players as players_repo
from volleytrack.db.repositories import teams as teams_repo


def list_teams(db: Session, user: User) -> list[Team]:
    return teams_repo.list_teams(db, user.id)


def get_team(db: Session, user: User, team_id: str) -> Team | None:
    return teams_repo.get_team(db, user.id, team_id)


def create_team(db: Session, user: User, *, name: str, **fields) -> Team:
    return teams_repo.create_team(db, user.id, name=name, **fields)


def update_team(db: Session, user: User, team_id: str, **fields) -> Team | None:
    return teams_repo.update_team(db, user.id, team_id, **fields)


def delete_team(db: Session, user: User, team_id: str) -> bool:
    return teams_repo.delete_team(db, user.id, team_id)


def list_players(db: Session, user: User, team_id: str) -> list[Player] | None:
    if teams_repo.get_team(db, user.id, team_id) is None:
        return None
    return players_repo.list_players(db, user.id, team_id)


def create_player(db: Session, user: User, team_id: str, number: int) -> Player | None:
    if teams_repo.get_team(db, user.id, team_id) is None:
        return None
    return players_repo.create_player(db, user.id, team_id=team_id, number=number)


def delete_player(db: Session, user: User, player_id: str) -> bool:
    return players_repo.delete_player(db, user.id, player_id)
