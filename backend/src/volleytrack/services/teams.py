"""Team and player services (thin orchestration over repositories).

DE: Team- und Spieler-Services (dünne Orchestrierung über Repositories).
"""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from volleytrack.db.models import (
    ActionTag,
    Calibration,
    Event,
    Lineup,
    Player,
    PlayerAnchor,
    Rally,
    Team,
    Track,
    User,
)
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
    """Delete a team and its players; references to them are cleared, not deleted.

    Events, tracks and rallies stay; they just lose the team/player link (stats keep
    their numbers until the stats job runs again).
    DE: Team und seine Spieler löschen; Verweise darauf werden geleert, nicht gelöscht.
    """
    team = teams_repo.get_team(db, user.id, team_id)
    if team is None:
        return False
    player_ids = list(
        db.scalars(select(Player.id).where(Player.team_id == team.id, Player.owner_id == user.id))
    )
    if player_ids:
        db.execute(update(Track).where(Track.player_id.in_(player_ids)).values(player_id=None))
    db.execute(
        update(Track).where(Track.team_id == team.id).values(team_id=None, team_confidence=None)
    )
    db.execute(
        update(Rally)
        .where(Rally.serving_team_id == team.id)
        .values(serving_team_id=None, serving_source=None)
    )
    db.execute(
        update(Rally)
        .where(Rally.point_team_id == team.id)
        .values(point_team_id=None, point_source=None)
    )
    db.execute(
        update(Calibration)
        .where(Calibration.near_side_team_id == team.id)
        .values(near_side_team_id=None)
    )
    for column in (Event.team_a_id, Event.team_b_id):
        db.execute(
            update(Event)
            .where(Event.owner_id == user.id, column == team.id)
            .values({column.key: None})
        )
    db.execute(
        Lineup.__table__.delete().where(Lineup.team_id == team.id, Lineup.owner_id == user.id)
    )
    db.execute(
        ActionTag.__table__.delete().where(
            ActionTag.team_id == team.id, ActionTag.owner_id == user.id
        )
    )
    # Anchors keep their click and number; they just lose the team.
    # DE: Anker behalten Klick und Nummer, verlieren nur das Team.
    db.execute(
        update(PlayerAnchor)
        .where(PlayerAnchor.team_id == team.id, PlayerAnchor.owner_id == user.id)
        .values(team_id=None)
    )
    db.execute(
        Player.__table__.delete().where(Player.team_id == team.id, Player.owner_id == user.id)
    )
    db.delete(team)
    db.commit()
    return True


def list_players(db: Session, user: User, team_id: str) -> list[Player] | None:
    if teams_repo.get_team(db, user.id, team_id) is None:
        return None
    return players_repo.list_players(db, user.id, team_id)


def create_player(db: Session, user: User, team_id: str, number: int) -> Player | None:
    if teams_repo.get_team(db, user.id, team_id) is None:
        return None
    if any(p.number == number for p in players_repo.list_players(db, user.id, team_id)):
        raise ValueError("player number already exists")
    return players_repo.create_player(db, user.id, team_id=team_id, number=number)


def delete_player(db: Session, user: User, player_id: str) -> bool:
    """Delete a player; their tracks become unassigned (team colour stays).

    DE: Spieler löschen; seine Tracks werden wieder „nicht zugeordnet“.
    """
    player = players_repo.get_player(db, user.id, player_id)
    if player is None:
        return False
    db.execute(update(Track).where(Track.player_id == player.id).values(player_id=None))
    db.delete(player)
    db.commit()
    return True
