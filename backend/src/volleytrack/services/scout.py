"""One team over all its events, to prepare for a match against it (SPEC §5.9h).

Only collects: what the shots, receptions and points mean is worked out where they are shown,
so that single events can be left out without asking again.
DE: Ein Team über alle seine Events, zur Vorbereitung auf ein Spiel gegen es. Hier wird nur
gesammelt; ausgewertet wird bei der Anzeige, damit einzelne Events wegfallen können, ohne neu
zu laden.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Event, User
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.services import actions as actions_service
from volleytrack.services import shots as shots_service


def team_scout(db: Session, user: User, storage: Storage, team_id: str) -> dict | None:
    """Shots, receptions and points of a team, event by event, newest first.

    DE: Schläge, Annahmen und Punkte eines Teams je Event, neuestes zuerst.
    """
    team = teams_repo.get_team(db, user.id, team_id)
    if team is None:
        return None
    events = db.scalars(
        select(Event).where(
            Event.owner_id == user.id,
            or_(Event.team_a_id == team_id, Event.team_b_id == team_id),
        )
    )
    out = []
    for event in sorted(events, key=lambda e: (e.date or date.min, e.created_at), reverse=True):
        played = actions_service.played_actions(db, user, event.id, storage)
        if played is None:
            continue
        shots, receptions = shots_service.played_shots(played, storage)
        other = event.team_b_id if event.team_a_id == team_id else event.team_a_id
        rival = teams_repo.get_team(db, user.id, other) if other else None
        out.append(
            {
                "event_id": event.id,
                "title": event.title,
                "date": event.date,
                "kind": event.kind,
                "opponent": rival.name if rival else None,
                "shots": [s for s in shots if s["team_id"] == team_id],
                "receptions": [r for r in receptions if r["team_id"] == team_id],
                **_points(played.rallies.values(), team_id),
            }
        )
    return {"team_id": team_id, "team": team.name, "events": out}


def _points(rallies: Iterable[dict], team_id: str) -> dict:
    """Rallies won on the own serve and on reception, of those with a known server and winner.

    DE: Gewonnene Ballwechsel bei eigenem Aufschlag und bei Annahme, soweit bekannt.
    """
    out = {"serve": {"won": 0, "of": 0}, "receive": {"won": 0, "of": 0}}
    for rally in rallies:
        server, winner = rally["serving_team_id"], rally["point_team_id"]
        if server is None or winner is None:
            continue
        part = out["serve" if server == team_id else "receive"]
        part["of"] += 1
        part["won"] += winner == team_id
    return out
