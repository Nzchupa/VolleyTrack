"""Notes of the owner on moments of a video (SPEC §5.9b).

DE: Notizen des Besitzers zu Momenten eines Videos.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import Note, User
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import score as score_service
from volleytrack.services.actions import RALLY_SLACK_S, rally_at


def event_notes(db: Session, user: User, event_id: str) -> list[dict] | None:
    """All notes of an event in the order of play, each with the rally it belongs to.

    DE: Alle Notizen eines Events in Spielreihenfolge, jede mit ihrem Ballwechsel.
    """
    score = score_service.event_score(db, user, event_id)
    if score is None:
        return None
    videos = videos_repo.list_videos(db, user.id, event_id)
    notes: dict[str, list[Note]] = {video.id: [] for video in videos}
    for note in db.scalars(
        select(Note)
        .where(Note.video_id.in_(notes), Note.owner_id == user.id)
        .order_by(Note.frame_idx, Note.created_at)
    ):
        notes[note.video_id].append(note)
    rallies: dict[str, list[dict]] = {video.id: [] for video in videos}
    for no, rally in enumerate(score["rallies"], start=1):
        rallies[rally["video_id"]].append({**rally, "no": no})

    out = []
    for video in videos:
        fps = video.fps or 25.0
        for note in notes[video.id]:
            rally = rally_at(rallies[video.id], note.frame_idx, RALLY_SLACK_S * fps)
            out.append(
                {
                    "id": note.id,
                    "video_id": video.id,
                    "video": video.original_filename,
                    "fps": fps,
                    "frame_idx": note.frame_idx,
                    "text": note.text,
                    "rally_id": rally["id"] if rally else None,
                    "rally_no": rally["no"] if rally else None,
                }
            )
    return out


def create_note(
    db: Session, user: User, *, video_id: str, frame_idx: int, text: str
) -> Note | None:
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    if video.duration_s and video.fps and frame_idx > video.duration_s * video.fps + 1:
        raise ValueError("frame is after the end of the video")
    note = Note(owner_id=user.id, video_id=video_id, frame_idx=frame_idx, text=text)
    db.add(note)
    db.commit()
    db.refresh(note)
    return note


def _get(db: Session, user: User, note_id: str) -> Note | None:
    return db.scalar(select(Note).where(Note.id == note_id, Note.owner_id == user.id))


def update_note(db: Session, user: User, note_id: str, text: str) -> Note | None:
    note = _get(db, user, note_id)
    if note is None:
        return None
    note.text = text
    db.commit()
    db.refresh(note)
    return note


def delete_note(db: Session, user: User, note_id: str) -> bool:
    note = _get(db, user, note_id)
    if note is None:
        return False
    db.delete(note)
    db.commit()
    return True
