"""Owner-scoped repository for players (children of teams).

DE: Owner-bezogenes Repository für Spieler (Kinder von Teams).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import Player, Team


def list_players(db: Session, owner_id: str, team_id: str) -> list[Player]:
    return list(
        db.scalars(
            select(Player)
            .join(Team, Player.team_id == Team.id)
            .where(Player.team_id == team_id, Team.owner_id == owner_id)
            .order_by(Player.number)
        )
    )


def get_player(db: Session, owner_id: str, player_id: str) -> Player | None:
    return db.scalar(
        select(Player)
        .join(Team, Player.team_id == Team.id)
        .where(Player.id == player_id, Team.owner_id == owner_id)
    )


def create_player(db: Session, owner_id: str, *, team_id: str, number: int) -> Player:
    player = Player(owner_id=owner_id, team_id=team_id, number=number)
    db.add(player)
    db.commit()
    db.refresh(player)
    return player


def delete_player(db: Session, owner_id: str, player_id: str) -> bool:
    player = get_player(db, owner_id, player_id)
    if player is None:
        return False
    db.delete(player)
    db.commit()
    return True
