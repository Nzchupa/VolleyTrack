"""Owner-scoped repository for teams.

DE: Owner-bezogenes Repository für Teams.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import Team


def list_teams(db: Session, owner_id: str) -> list[Team]:
    return list(db.scalars(select(Team).where(Team.owner_id == owner_id).order_by(Team.name)))


def get_team(db: Session, owner_id: str, team_id: str) -> Team | None:
    return db.scalar(select(Team).where(Team.id == team_id, Team.owner_id == owner_id))


def create_team(db: Session, owner_id: str, *, name: str, **fields) -> Team:
    team = Team(owner_id=owner_id, name=name, **fields)
    db.add(team)
    db.commit()
    db.refresh(team)
    return team


def update_team(db: Session, owner_id: str, team_id: str, **fields) -> Team | None:
    team = get_team(db, owner_id, team_id)
    if team is None:
        return None
    for key, value in fields.items():
        setattr(team, key, value)
    db.commit()
    db.refresh(team)
    return team


def delete_team(db: Session, owner_id: str, team_id: str) -> bool:
    team = get_team(db, owner_id, team_id)
    if team is None:
        return False
    db.delete(team)
    db.commit()
    return True
