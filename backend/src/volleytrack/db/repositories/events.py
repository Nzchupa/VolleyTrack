"""Owner-scoped repository for events.

DE: Owner-bezogenes Repository für Events.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from volleytrack.db.models import Event, Video


def list_events(
    db: Session,
    owner_id: str,
    *,
    kind: str | None = None,
    query: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
) -> list[Event]:
    statement = select(Event).where(Event.owner_id == owner_id)
    if kind is not None:
        statement = statement.where(Event.kind == kind)
    if query:
        statement = statement.where(Event.title.ilike(f"%{query}%"))
    if from_date is not None:
        statement = statement.where(Event.date >= from_date)
    if to_date is not None:
        statement = statement.where(Event.date <= to_date)
    return list(db.scalars(statement.order_by(Event.date.desc(), Event.created_at.desc())))


def video_counts(db: Session, owner_id: str) -> dict[str, dict[str, int]]:
    """Number of videos per event and status.

    DE: Anzahl der Videos je Event und Status.
    """
    rows = db.execute(
        select(Video.event_id, Video.status, func.count())
        .where(Video.owner_id == owner_id)
        .group_by(Video.event_id, Video.status)
    )
    counts: dict[str, dict[str, int]] = {}
    for event_id, status, count in rows:
        counts.setdefault(event_id, {})[status] = count
    return counts


def get_event(db: Session, owner_id: str, event_id: str) -> Event | None:
    return db.scalar(select(Event).where(Event.id == event_id, Event.owner_id == owner_id))


def create_event(db: Session, owner_id: str, **fields) -> Event:
    event = Event(owner_id=owner_id, **fields)
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def update_event(db: Session, owner_id: str, event_id: str, **fields) -> Event | None:
    event = get_event(db, owner_id, event_id)
    if event is None:
        return None
    for key, value in fields.items():
        setattr(event, key, value)
    db.commit()
    db.refresh(event)
    return event


def delete_event(db: Session, owner_id: str, event_id: str) -> bool:
    event = get_event(db, owner_id, event_id)
    if event is None:
        return False
    db.delete(event)
    db.commit()
    return True
