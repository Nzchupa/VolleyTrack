"""One player (team + number) from event to event (SPEC §5.10a).

DE: Ein Spieler (Team + Nummer) von Event zu Event.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Event, User
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.services import actions as actions_service
from volleytrack.services import stats as stats_service

NUMBERS = (
    "visible_s",
    "estimated_s",
    "distance_m",
    "distance_per_min",
    "avg_speed_mps",
    "max_speed_mps",
    "sprints",
    "zones_pct",
)


def player_profile(
    db: Session, user: User, storage: Storage, team_id: str, number: int
) -> dict | None:
    """Every event the player took part in, oldest first, with movement and tagged actions.

    ``outdated``: computed before positions were smoothed the present way (D44). Those
    distances and speeds are far too high and must not be compared with newer ones.
    DE: Jedes Event des Spielers, ältestes zuerst, mit Bewegung und markierten Aktionen.
    ``outdated``: vor der heutigen Glättung (D44) berechnet; diese Werte sind viel zu hoch
    und nicht mit neueren vergleichbar.
    """
    team = teams_repo.get_team(db, user.id, team_id)
    if team is None:
        return None
    # Trainings may have no teams, yet their players can be numbered.
    # DE: Trainings haben evtl. keine Teams, ihre Spieler aber Nummern.
    played = db.scalars(
        select(Event).where(
            Event.owner_id == user.id,
            or_(
                Event.team_a_id == team_id,
                Event.team_b_id == team_id,
                Event.kind == "training",
            ),
        )
    )
    key = f"player:{team_id}:{number}"
    events = []
    for event in sorted(played, key=lambda e: (e.date or date.max, e.created_at)):
        player = stats_service.event_players(db, user, storage, event.id).get(key)
        tagged = (actions_service.event_actions(db, user, event.id, storage) or {}).get(
            "players", []
        )
        actions = next(
            (p for p in tagged if p["team_id"] == team_id and p["number"] == number), None
        )
        if player is None and actions is None:
            continue
        other = event.team_b_id if event.team_a_id == team_id else event.team_a_id
        rival = teams_repo.get_team(db, user.id, other) if other else None
        events.append(
            {
                "event_id": event.id,
                "title": event.title,
                "date": event.date,
                "kind": event.kind,
                "opponent": rival.name if rival else None,
                "stats": {name: player[name] for name in NUMBERS} if player else None,
                # The share of guessed time is kept since the same version.
                # DE: Der geschätzte Zeitanteil wird seit derselben Version gespeichert.
                "outdated": player is not None and player["estimated_s"] is None,
                # None: nothing was tagged in this event, for nobody.
                # DE: None: in diesem Event wurde für niemanden etwas markiert.
                "actions": {
                    name: actions[name] if actions else 0 for name in actions_service.COUNTS
                }
                if tagged
                else None,
            }
        )
    return {"team_id": team_id, "team": team.name, "number": number, "events": events}
