"""Rally CRUD and population services.

DE: Rally-CRUD- und Befüllungs-Services.
"""

from __future__ import annotations

import json

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Rally, User, Video
from volleytrack.db.repositories import videos as videos_repo


def _get_rally(db: Session, user: User, rally_id: str) -> Rally | None:
    return db.scalar(
        select(Rally)
        .join(Video, Rally.video_id == Video.id)
        .where(Rally.id == rally_id, Video.owner_id == user.id)
    )


def list_rallies(db: Session, user: User, video_id: str) -> list[Rally] | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    return list(
        db.scalars(
            select(Rally)
            .where(Rally.video_id == video_id, Rally.deleted.is_(False))
            .order_by(Rally.frame_start)
        )
    )


def ball_hints(db: Session, user: User, storage: Storage, video_id: str) -> dict[str, dict]:
    """Ball hints per rally id from the last stats run (empty when there is no ball pass).

    DE: Ball-Hinweise pro Ballwechsel-ID aus dem letzten Statistiklauf.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return {}
    path = storage.path_for(f"{video.storage_dir}/ball_hints.json")
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return {key: value for key, value in data.items() if value}


def create_rally(
    db: Session, user: User, *, video_id: str, frame_start: int, frame_end: int
) -> Rally | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    rally = Rally(video_id=video_id, frame_start=frame_start, frame_end=frame_end, source="manual")
    db.add(rally)
    db.commit()
    db.refresh(rally)
    return rally


def update_rally(db: Session, user: User, rally_id: str, **fields) -> Rally | None:
    rally = _get_rally(db, user, rally_id)
    if rally is None:
        return None
    for key, value in fields.items():
        setattr(rally, key, value)
    db.commit()
    db.refresh(rally)
    return rally


def delete_rally(db: Session, user: User, rally_id: str) -> bool:
    rally = _get_rally(db, user, rally_id)
    if rally is None:
        return False
    rally.deleted = True
    db.commit()
    return True


def populate_rallies(db: Session, video: Video, rallies: list) -> int:
    """Recreate the auto rally rows for a video."""
    db.execute(delete(Rally).where(Rally.video_id == video.id, Rally.source == "auto"))
    for rally in rallies:
        db.add(
            Rally(
                video_id=video.id,
                frame_start=rally.frame_start,
                frame_end=rally.frame_end,
                source="auto",
            )
        )
    db.commit()
    return len(rallies)
