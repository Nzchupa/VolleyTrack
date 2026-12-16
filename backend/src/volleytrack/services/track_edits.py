"""Track edit log services (append-only, undo).

DE: Track-Edit-Log-Services (append-only, Undo).
"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import Job, Player, Track, TrackEdit, User, Video, utcnow
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo


def _enqueue_refresh(db: Session, user: User, *, video_id: str) -> None:
    """Enqueue postprocess → stats so edits are reflected in the derived stats.

    A postprocess that is still queued reads the edit log when it starts, so it already
    covers this edit: several quick edits (or an edit and its undo) share one refresh.
    DE: Ein noch wartendes Postprocessing liest das Edit-Log erst beim Start und deckt
    dieses Edit schon ab: mehrere schnelle Edits teilen sich einen Durchlauf.
    """
    db.flush()
    pending = db.scalar(
        select(Job.id)
        .where(
            Job.video_id == video_id,
            Job.kind == "postprocess",
            Job.status == "queued",
        )
        .limit(1)
    )
    if pending is not None:
        return
    base = utcnow()
    db.add(
        Job(
            owner_id=user.id,
            video_id=video_id,
            kind="postprocess",
            status="queued",
            created_at=base,
        )
    )
    db.add(
        Job(
            owner_id=user.id,
            video_id=video_id,
            kind="stats",
            status="queued",
            created_at=base + timedelta(microseconds=1),
        )
    )


def _append_and_refresh(
    db: Session, user: User, *, video_id: str, op: str, payload: dict
) -> TrackEdit:
    """Append an edit to the log and enqueue a postprocess + stats refresh."""
    edit = TrackEdit(video_id=video_id, op=op, payload=payload)
    db.add(edit)
    _enqueue_refresh(db, user, video_id=video_id)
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
    refresh: bool = True,
) -> Track | None:
    """Assign a track to a (team, number) player.

    Creates the player if missing, updates the track row for display, and appends the
    assign edit to the log. ``refresh=False`` skips enqueueing postprocess + stats, for
    callers that assign many tracks and enqueue once.
    DE: Einen Track einem (Team, Nummer)-Spieler zuordnen.
    """
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    # The team must belong to the same owner, or a foreign team id could be attached.
    # DE: Das Team muss demselben Besitzer gehören.
    if teams_repo.get_team(db, user.id, team_id) is None:
        return None
    track = db.scalar(select(Track).where(Track.video_id == video_id, Track.track_no == track_no))
    if track is None:
        return None

    player = db.scalar(
        select(Player).where(
            Player.team_id == team_id, Player.number == number, Player.owner_id == user.id
        )
    )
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
    if refresh:
        _enqueue_refresh(db, user, video_id=video_id)
    db.commit()
    db.refresh(track)
    return track


def enqueue_refresh(db: Session, user: User, *, video_id: str) -> None:
    """Enqueue one postprocess + stats refresh and commit."""
    _enqueue_refresh(db, user, video_id=video_id)
    db.commit()


def set_identity(
    db: Session, user: User, *, video_id: str, track_no: int, identity: str
) -> TrackEdit | None:
    """Move a track to another slot (e.g. "B4"), or a new one; logged and undoable.

    DE: Einen Track in einen anderen (oder neuen) Slot verschieben; geloggt, rückgängig machbar.
    """
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    if _get_track(db, video_id, track_no) is None:
        return None
    identity = identity.strip()
    if not identity or len(identity) > 8:
        raise ValueError("identity must be 1-8 characters")
    return _append_and_refresh(
        db,
        user,
        video_id=video_id,
        op="identity",
        payload={"track_no": track_no, "identity": identity},
    )


def _get_edit(db: Session, user: User, edit_id: str) -> TrackEdit | None:
    return db.scalar(
        select(TrackEdit)
        .join(Video, TrackEdit.video_id == Video.id)
        .where(TrackEdit.id == edit_id, Video.owner_id == user.id)
    )


def undo_edit(db: Session, user: User, edit_id: str) -> TrackEdit | None:
    edit = _get_edit(db, user, edit_id)
    if edit is None:
        return None
    edit.undone = True

    # Revert the Track.hidden side-effect so the undo is visible immediately.
    op = edit.op
    if op in ("delete", "restore"):
        track = _get_track(db, edit.video_id, int(edit.payload["track_no"]))
        if track is not None:
            track.hidden = op == "restore"  # undo restore → hide again, undo delete → unhide
    elif op == "merge":
        for track_no in edit.payload.get("track_nos", [])[1:]:
            track = _get_track(db, edit.video_id, int(track_no))
            if track is not None:
                track.hidden = False

    _enqueue_refresh(db, user, video_id=edit.video_id)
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


def non_undone_edits(db: Session, video_id: str) -> list[dict]:
    """Return non-undone edits in apply_edits format: ``{"op", **payload}``."""
    edits = db.scalars(
        select(TrackEdit)
        .where(TrackEdit.video_id == video_id, TrackEdit.undone.is_(False))
        .order_by(TrackEdit.created_at)
    ).all()
    return [{"op": edit.op, **edit.payload} for edit in edits]
