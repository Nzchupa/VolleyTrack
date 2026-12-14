"""Track edit log services (append-only, undo).

DE: Track-Edit-Log-Services (append-only, Undo).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import TrackEdit, User, Video
from volleytrack.db.repositories import videos as videos_repo


def add_edit(db: Session, user: User, *, video_id: str, op: str, payload: dict) -> TrackEdit | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    edit = TrackEdit(video_id=video_id, op=op, payload=payload)
    db.add(edit)
    db.commit()
    db.refresh(edit)
    return edit


def undo_edit(db: Session, user: User, edit_id: str) -> TrackEdit | None:
    edit = db.scalar(
        select(TrackEdit)
        .join(Video, TrackEdit.video_id == Video.id)
        .where(TrackEdit.id == edit_id, Video.owner_id == user.id)
    )
    if edit is None:
        return None
    edit.undone = True
    db.commit()
    db.refresh(edit)
    return edit
