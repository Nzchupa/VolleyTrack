"""Event services (thin orchestration over repositories).

DE: Event-Services (dünne Orchestrierung über Repositories).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from volleytrack.db.models import Event, User
from volleytrack.db.repositories import events as events_repo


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


def get_event(db: Session, user: User, event_id: str) -> Event | None:
    return events_repo.get_event(db, user.id, event_id)


def create_event(db: Session, user: User, **fields) -> Event:
    return events_repo.create_event(db, user.id, **fields)


def update_event(db: Session, user: User, event_id: str, **fields) -> Event | None:
    return events_repo.update_event(db, user.id, event_id, **fields)


def delete_event(db: Session, user: User, event_id: str) -> bool:
    return events_repo.delete_event(db, user.id, event_id)
