"""Owner-scoped repository for videos (children of events).

DE: Owner-bezogenes Repository für Videos (Kinder von Events).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import Event, Video


def list_videos(db: Session, owner_id: str, event_id: str) -> list[Video]:
    return list(
        db.scalars(
            select(Video)
            .join(Event, Video.event_id == Event.id)
            .where(Video.event_id == event_id, Event.owner_id == owner_id)
            .order_by(Video.order_index)
        )
    )


def get_video(db: Session, owner_id: str, video_id: str) -> Video | None:
    return db.scalar(
        select(Video)
        .join(Event, Video.event_id == Event.id)
        .where(Video.id == video_id, Event.owner_id == owner_id)
    )


def create_video(db: Session, owner_id: str, *, event_id: str, **fields) -> Video:
    video = Video(owner_id=owner_id, event_id=event_id, **fields)
    db.add(video)
    db.commit()
    db.refresh(video)
    return video


def update_video(db: Session, owner_id: str, video_id: str, **fields) -> Video | None:
    video = get_video(db, owner_id, video_id)
    if video is None:
        return None
    for key, value in fields.items():
        setattr(video, key, value)
    db.commit()
    db.refresh(video)
    return video


def delete_video(db: Session, owner_id: str, video_id: str) -> bool:
    video = get_video(db, owner_id, video_id)
    if video is None:
        return False
    db.delete(video)
    db.commit()
    return True
