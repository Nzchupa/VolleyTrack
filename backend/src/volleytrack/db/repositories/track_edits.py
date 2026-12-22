"""Track edit log queries (the video is already owner-checked by the caller).

DE: Abfragen des Track-Edit-Logs (das Video ist vom Aufrufer bereits geprüft).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import TrackEdit


def active_edits(db: Session, video_id: str) -> list[TrackEdit]:
    """Edits that are not undone, oldest first."""
    return list(
        db.scalars(
            select(TrackEdit)
            .where(TrackEdit.video_id == video_id, TrackEdit.undone.is_(False))
            .order_by(TrackEdit.created_at)
        )
    )


def non_undone_edits(db: Session, video_id: str) -> list[dict]:
    """Active edits as ``{"op", **payload}``, the format ``cv.edits.replay`` takes."""
    return [{"op": edit.op, **edit.payload} for edit in active_edits(db, video_id)]
