"""Track edit log services (append-only, undo).

DE: Track-Edit-Log-Services (append-only, Undo).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import Job, Player, Track, TrackEdit, User, Video
from volleytrack.db.repositories import videos as videos_repo


def _append_and_refresh(
    db: Session, user: User, *, video_id: str, op: str, payload: dict
) -> TrackEdit:
    """Append an edit to the log and enqueue a stats refresh job."""
    edit = TrackEdit(video_id=video_id, op=op, payload=payload)
    db.add(edit)
    db.add(Job(owner_id=user.id, video_id=video_id, kind="stats", status="queued"))
    db.commit()
    db.refresh(edit)
    return edit


def add_edit(db: Session, user: User, *, video_id: str, op: str, payload: dict) -> TrackEdit | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    edit = TrackEdit(video_id=video_id, op=op, payload=payload)
    db.add(edit)
    db.commit()
    db.refresh(edit)
    return edit


def assign_track(
    db: Session,
    user: User,
    *,
    video_id: str,
    track_no: int,
    team_id: str,
    number: int,
) -> Track | None:
    """Assign a track to a (team, number) player.

    Creates the player if missing, updates the track row for display, and appends the
    assign edit to the log.
    DE: Einen Track einem (Team, Nummer)-Spieler zuordnen.
    """
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    track = db.scalar(select(Track).where(Track.video_id == video_id, Track.track_no == track_no))
    if track is None:
        return None

    player = db.scalar(select(Player).where(Player.team_id == team_id, Player.number == number))
    if player is None:
        player = Player(owner_id=user.id, team_id=team_id, number=number)
        db.add(player)
        db.flush()

    track.team_id = team_id
    track.player_id = player.id
    track.team_confidence = 1.0
    db.add(
        TrackEdit(
            video_id=video_id,
            op="assign",
            payload={"track_no": track_no, "team_id": team_id, "number": number},
        )
    )
    db.commit()
    db.refresh(track)
    return track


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


def _get_track(db: Session, video_id: str, track_no: int) -> Track | None:
    return db.scalar(select(Track).where(Track.video_id == video_id, Track.track_no == track_no))


def delete_track(db: Session, user: User, *, video_id: str, track_no: int) -> TrackEdit | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    track = _get_track(db, video_id, track_no)
    if track is None:
        return None
    track.hidden = True
    return _append_and_refresh(
        db, user, video_id=video_id, op="delete", payload={"track_no": track_no}
    )


def restore_track(db: Session, user: User, *, video_id: str, track_no: int) -> TrackEdit | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    track = _get_track(db, video_id, track_no)
    if track is None:
        return None
    track.hidden = False
    return _append_and_refresh(
        db, user, video_id=video_id, op="restore", payload={"track_no": track_no}
    )


def merge_tracks(
    db: Session, user: User, *, video_id: str, track_nos: list[int]
) -> TrackEdit | None:
    """Merge several tracks; rejects overlapping time ranges (SPEC §9.4)."""
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    if len(track_nos) < 2:
        raise ValueError("merge requires at least two tracks")
    tracks = list(
        db.scalars(select(Track).where(Track.video_id == video_id, Track.track_no.in_(track_nos)))
    )
    if len(tracks) != len(track_nos):
        return None

    ranges = sorted((track.frame_from, track.frame_to) for track in tracks)
    for (_, a_to), (b_from, _) in zip(ranges, ranges[1:], strict=False):
        if b_from <= a_to:
            raise ValueError("tracks overlap in time and cannot be merged")

    for track in tracks[1:]:
        track.hidden = True
    return _append_and_refresh(
        db, user, video_id=video_id, op="merge", payload={"track_nos": track_nos}
    )


def split_track(
    db: Session, user: User, *, video_id: str, track_no: int, frame_idx: int
) -> TrackEdit | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    track = _get_track(db, video_id, track_no)
    if track is None:
        return None
    return _append_and_refresh(
        db,
        user,
        video_id=video_id,
        op="split",
        payload={"track_no": track_no, "frame_idx": frame_idx},
    )
