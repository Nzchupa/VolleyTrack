"""Event services (thin orchestration over repositories).

DE: Event-Services (dünne Orchestrierung über Repositories).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Event, User
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import score_check
from volleytrack.services import videos as videos_service


def list_events(
    db: Session,
    user: User,
    *,
    kind: str | None = None,
    query: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[Event]:
    return events_repo.list_events(
        db, user.id, kind=kind, query=query, from_date=from_date, to_date=to_date
    )


def video_counts(db: Session, user: User) -> dict[str, dict[str, int]]:
    return events_repo.video_counts(db, user.id)


def get_event(db: Session, user: User, event_id: str) -> Event | None:
    return events_repo.get_event(db, user.id, event_id)


def _check_teams(db: Session, user: User, fields: dict) -> None:
    for key in ("team_a_id", "team_b_id"):
        if fields.get(key) and teams_repo.get_team(db, user.id, fields[key]) is None:
            raise ValueError("team not found")


def create_event(db: Session, user: User, **fields) -> Event:
    _check_teams(db, user, fields)
    return events_repo.create_event(db, user.id, **fields)


def update_event(db: Session, user: User, event_id: str, **fields) -> Event | None:
    _check_teams(db, user, fields)
    return events_repo.update_event(db, user.id, event_id, **fields)


def delete_event(db: Session, user: User, storage: Storage, event_id: str) -> bool:
    """Delete an event with all its videos (files, jobs, tracks, rallies …).

    DE: Ereignis mit allen Videos (Dateien, Jobs, Tracks, Ballwechsel …) löschen.
    """
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return False
    for video in videos_repo.list_videos(db, user.id, event_id):
        videos_service.remove_video(db, storage, video)
    score_check.forget(db, user, event_id)
    db.delete(event)
    db.commit()
    return True
