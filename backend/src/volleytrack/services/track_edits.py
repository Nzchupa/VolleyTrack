"""Track edit log services (append-only, undo).

Every action appends to the log and brings the track rows in line with it at once
(``tracks.populate_tracks``); positions and stats follow in a background refresh.
DE: Track-Edit-Log-Services (append-only, Undo). Jede Aktion schreibt ins Log und gleicht
die Track-Zeilen sofort an; Positionen und Statistik folgen im Hintergrund.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.edits import SPLIT_TRACK_BASE, TrackTable, remap_edits, replay
from volleytrack.db.models import (
    Job,
    Player,
    Track,
    TrackEdit,
    User,
    Video,
    new_uuid,
    utcnow,
)
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import track_edits as edits_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.db.repositories.track_edits import non_undone_edits
from volleytrack.services import tracks as tracks_service

__all__ = ["non_undone_edits"]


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
    db: Session, user: User, storage: Storage, *, video: Video, op: str, payload: dict
) -> TrackEdit:
    """Append an edit to the log, update the track rows and enqueue postprocess + stats."""
    edit = TrackEdit(video_id=video.id, op=op, payload=payload)
    db.add(edit)
    _enqueue_refresh(db, user, video_id=video.id)
    tracks_service.populate_tracks(db, video, storage)
    db.commit()
    db.refresh(edit)
    return edit


def assign_tracks(
    db: Session,
    user: User,
    storage: Storage,
    *,
    video_id: str,
    track_nos: list[int],
    team_id: str,
    number: int,
    batch: str | None = None,
    refresh: bool = True,
) -> list[int] | None:
    """Assign tracks to a (team, number) player; creates the player if missing.

    Edits with the same ``batch`` are undone together. ``refresh=False`` skips enqueueing
    postprocess + stats, for callers that assign several players and enqueue once.
    DE: Tracks einem (Team, Nummer)-Spieler zuordnen. Edits mit gleichem ``batch`` werden
    gemeinsam rückgängig gemacht.
    """
    if not 1 <= number <= 99:
        raise ValueError("jersey numbers are 1-99")
    video = videos_repo.get_video(db, user.id, video_id)
    # The team must belong to the same owner, or a foreign team id could be attached.
    # DE: Das Team muss demselben Besitzer gehören.
    if video is None or teams_repo.get_team(db, user.id, team_id) is None:
        return None
    known = set(
        db.scalars(
            select(Track.track_no).where(Track.video_id == video_id, Track.track_no.in_(track_nos))
        )
    )
    track_nos = [no for no in track_nos if no in known]
    if not track_nos:
        return None

    player = db.scalar(
        select(Player).where(
            Player.team_id == team_id, Player.number == number, Player.owner_id == user.id
        )
    )
    if player is None:
        db.add(Player(owner_id=user.id, team_id=team_id, number=number))
    batch = batch or (new_uuid() if len(track_nos) > 1 else None)
    base = utcnow()
    for i, no in enumerate(track_nos):
        payload = {"track_no": no, "team_id": team_id, "number": number}
        if batch:
            payload["batch"] = batch
        db.add(
            TrackEdit(
                video_id=video_id,
                op="assign",
                payload=payload,
                created_at=base + timedelta(microseconds=i),
            )
        )
    if refresh:
        _enqueue_refresh(db, user, video_id=video_id)
    db.flush()
    tracks_service.populate_tracks(db, video, storage)
    return track_nos


def enqueue_refresh(db: Session, user: User, *, video_id: str) -> None:
    """Enqueue one postprocess + stats refresh and commit."""
    _enqueue_refresh(db, user, video_id=video_id)
    db.commit()


def set_identity(
    db: Session, user: User, storage: Storage, *, video_id: str, track_no: int, identity: str
) -> TrackEdit | None:
    """Move a track to another slot (e.g. "B4"), or a new one; logged and undoable.

    DE: Einen Track in einen anderen (oder neuen) Slot verschieben; geloggt, rückgängig machbar.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None or _get_track(db, video_id, track_no) is None:
        return None
    identity = identity.strip()
    if not identity or len(identity) > 8:
        raise ValueError("identity must be 1-8 characters")
    return _append_and_refresh(
        db,
        user,
        storage,
        video=video,
        op="identity",
        payload={"track_no": track_no, "identity": identity},
    )


def list_edits(db: Session, user: User, video_id: str) -> list[TrackEdit] | None:
    """Edits that are not undone, oldest first; None if the video is not the user's."""
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    return edits_repo.active_edits(db, video_id)


def undo_edit(db: Session, user: User, storage: Storage, edit_id: str) -> TrackEdit | None:
    """Undo one edit, or all edits made in the same action (``batch``).

    DE: Ein Edit rückgängig machen, oder alle Edits derselben Aktion (``batch``).
    """
    edit = db.scalar(
        select(TrackEdit)
        .join(Video, TrackEdit.video_id == Video.id)
        .where(TrackEdit.id == edit_id, Video.owner_id == user.id)
    )
    if edit is None:
        return None
    _undo(db, user, storage, edit)
    return edit


def undo_last(db: Session, user: User, storage: Storage, video_id: str) -> TrackEdit | None:
    """Undo the newest action of a video; None when there is nothing left to undo.

    DE: Die neueste Aktion eines Videos rückgängig machen; None, wenn es keine gibt.
    """
    edits = list_edits(db, user, video_id)
    if not edits:
        return None
    _undo(db, user, storage, edits[-1])
    return edits[-1]


def _undo(db: Session, user: User, storage: Storage, edit: TrackEdit) -> None:
    active = edits_repo.active_edits(db, edit.video_id)
    batch = edit.payload.get("batch")
    undone = [e for e in active if e.id == edit.id or (batch and e.payload.get("batch") == batch)]
    # What the edit said about its tracks no longer holds, unless an older edit says so.
    # DE: Was das Edit über seine Tracks sagte, gilt nicht mehr, außer ein älteres sagt es.
    forget: set[int] = set()
    before = replay([{"op": e.op, **e.payload} for e in active])
    for item in undone:
        item.undone = True
        if item.op in ("delete", "restore", "assign", "merge"):
            nos = item.payload.get("track_nos") or [item.payload["track_no"]]
            forget |= {int(n) for n in nos} | {before.current(int(n)) for n in nos}
    _enqueue_refresh(db, user, video_id=edit.video_id)
    video = db.get(Video, edit.video_id)
    if video is not None:
        tracks_service.populate_tracks(db, video, storage, forget=forget)
    db.commit()
    db.refresh(edit)


def _get_track(db: Session, video_id: str, track_no: int) -> Track | None:
    return db.scalar(select(Track).where(Track.video_id == video_id, Track.track_no == track_no))


def hide_or_restore(
    db: Session, user: User, storage: Storage, *, video_id: str, track_no: int, hide: bool
) -> TrackEdit | None:
    """Delete a track from the results, or bring it (or a filtered one) back.

    DE: Einen Track aus den Ergebnissen löschen oder zurückholen.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None or _get_track(db, video_id, track_no) is None:
        return None
    return _append_and_refresh(
        db,
        user,
        storage,
        video=video,
        op="delete" if hide else "restore",
        payload={"track_no": track_no},
    )


def merge_tracks(
    db: Session, user: User, storage: Storage, *, video_id: str, track_nos: Iterable[int]
) -> TrackEdit | None:
    """Merge several tracks into the first; rejects overlapping time ranges (SPEC §9.4)."""
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    nos = list(dict.fromkeys(track_nos))
    if len(nos) < 2:
        raise ValueError("merge requires at least two tracks")
    tracks = list(
        db.scalars(select(Track).where(Track.video_id == video_id, Track.track_no.in_(nos)))
    )
    if len(tracks) != len(nos):
        return None

    if _share_frames(db, storage, video, nos):
        raise ValueError("tracks overlap in time and cannot be merged")
    return _append_and_refresh(
        db, user, storage, video=video, op="merge", payload={"track_nos": nos}
    )


def _share_frames(db: Session, storage: Storage, video: Video, track_nos: list[int]) -> bool:
    """True when two of the tracks are seen in the same frame.

    Frames, not time ranges: a merged track may have a hole that the missing piece fits.
    DE: Frames statt Zeitspannen: ein zusammengeführter Track kann eine passende Lücke haben.
    """
    frames = tracks_service.track_frames(db, video, storage, track_nos)
    return len(frames) != len(set(frames))


def split_track(
    db: Session, user: User, storage: Storage, *, video_id: str, track_no: int, frame_idx: int
) -> TrackEdit | None:
    """Cut a track before ``frame_idx``; the second part becomes a track of its own.

    DE: Einen Track vor ``frame_idx`` schneiden; der zweite Teil wird ein eigener Track.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    track = _get_track(db, video_id, track_no) if video is not None else None
    if video is None or track is None:
        return None
    if not track.frame_from < frame_idx <= track.frame_to:
        raise ValueError("the cut must be inside the track")
    used = [
        int(payload.get("new_track_no") or 0)
        for payload in db.scalars(
            select(TrackEdit.payload).where(TrackEdit.video_id == video_id, TrackEdit.op == "split")
        )
    ]
    return _append_and_refresh(
        db,
        user,
        storage,
        video=video,
        op="split",
        payload={
            "track_no": track_no,
            "frame_idx": frame_idx,
            "new_track_no": max([SPLIT_TRACK_BASE, *used]) + 1,
        },
    )


def carry_over(db: Session, video: Video, old: TrackTable, new: TrackTable) -> tuple[int, int]:
    """Move the edit log to a new tracking run: (edits kept, edits there were).

    The old edits stay in the log as undone; their translations are appended.
    DE: Edit-Log auf einen neuen Tracking-Lauf übertragen. Die alten Edits bleiben als
    rückgängig gemacht im Log, ihre Übersetzungen werden angehängt.
    """
    edits = edits_repo.active_edits(db, video.id)
    if not edits:
        return 0, 0
    translated = remap_edits(old, new, [{"op": e.op, **e.payload} for e in edits])
    base = utcnow()
    added = 0
    for edit, items in zip(edits, translated, strict=True):
        edit.undone = True
        # One action stays one undo step, also when it now covers several tracks.
        # DE: Eine Aktion bleibt ein Undo-Schritt, auch wenn sie nun mehrere Tracks betrifft.
        batch = edit.payload.get("batch") or (edit.id if len(items) > 1 else None)
        for item in items:
            payload = {key: value for key, value in item.items() if key != "op"}
            if batch:
                payload["batch"] = batch
            db.add(
                TrackEdit(
                    video_id=video.id,
                    op=item["op"],
                    payload=payload,
                    created_at=base + timedelta(microseconds=added),
                )
            )
            added += 1
    db.flush()
    return sum(1 for items in translated if items), len(edits)
