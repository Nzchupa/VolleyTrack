"""Rally CRUD and population services.

DE: Rally-CRUD- und Befüllungs-Services.
"""

from __future__ import annotations

import json

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Event, Rally, User, Video
from volleytrack.db.repositories import videos as videos_repo

POINT_SOURCES = ("manual", "auto")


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
    """Change rally boundaries, point winner, serving team or set-start override.

    Setting ``point_team_id`` / ``serving_team_id`` by hand marks its source 'manual';
    clearing it clears the source. Teams must be the event's team A or B.
    DE: Grenzen, Punktgewinner, Aufschlagteam oder Satzbeginn ändern; von Hand gesetzte
    Werte bekommen die Quelle 'manual'. Teams müssen Team A oder B der Veranstaltung sein.
    """
    rally = _get_rally(db, user, rally_id)
    if rally is None:
        return None
    for key in ("point_team_id", "serving_team_id"):
        if fields.get(key) is not None:
            _check_event_team(db, rally, fields[key])
    if "point_team_id" in fields:
        source = fields.pop("point_source", None) or "manual"
        if source not in POINT_SOURCES:
            raise ValueError("point_source must be 'manual' or 'auto'")
        rally.point_source = source if fields["point_team_id"] is not None else None
    fields.pop("point_source", None)
    if "serving_team_id" in fields:
        rally.serving_source = "manual" if fields["serving_team_id"] is not None else None
    for key, value in fields.items():
        setattr(rally, key, value)
    if rally.frame_end <= rally.frame_start:
        raise ValueError("frame_end must be after frame_start")
    db.commit()
    db.refresh(rally)
    return rally


def _check_event_team(db: Session, rally: Rally, team_id: str) -> None:
    video = db.get(Video, rally.video_id)
    event = db.get(Event, video.event_id) if video is not None else None
    if event is None or team_id not in (event.team_a_id, event.team_b_id):
        raise ValueError("team is not team A or B of this event")


def delete_rally(db: Session, user: User, rally_id: str) -> bool:
    rally = _get_rally(db, user, rally_id)
    if rally is None:
        return False
    rally.deleted = True
    db.commit()
    return True


def populate_rallies(db: Session, video: Video, rallies: list) -> int:
    """Recreate the auto rally rows for a video, keeping what the owner entered.

    Point winner, manual server and set-start override of an old auto rally move to the
    new auto rally that overlaps it most, so re-processing does not lose the score.
    DE: Auto-Ballwechsel neu anlegen; Punktgewinner, manueller Aufschlag und Satzbeginn
    eines alten Auto-Ballwechsels gehen an den neuen mit der größten Überlappung.
    """
    old = list(
        db.scalars(
            select(Rally).where(
                Rally.video_id == video.id, Rally.source == "auto", Rally.deleted.is_(False)
            )
        )
    )
    kept = [
        r
        for r in old
        if r.point_team_id is not None or r.serving_source == "manual" or r.set_start is not None
    ]
    db.execute(delete(Rally).where(Rally.video_id == video.id, Rally.source == "auto"))
    new_rows = []
    for rally in rallies:
        row = Rally(
            video_id=video.id,
            frame_start=rally.frame_start,
            frame_end=rally.frame_end,
            source="auto",
        )
        db.add(row)
        new_rows.append(row)
    for prev in kept:
        best, best_overlap = None, 0
        for row in new_rows:
            overlap = min(prev.frame_end, row.frame_end) - max(prev.frame_start, row.frame_start)
            if overlap > best_overlap:
                best, best_overlap = row, overlap
        if best is None or best.point_team_id is not None:
            continue
        best.point_team_id = prev.point_team_id
        best.point_source = prev.point_source
        best.set_start = prev.set_start
        if prev.serving_source == "manual":
            best.serving_team_id = prev.serving_team_id
            best.serving_source = "manual"
    db.commit()
    return len(rallies)
