"""Track table population and listing.

DE: Befüllung und Auflistung der Track-Tabelle.
"""

from __future__ import annotations

import numpy as np
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.edits import replay
from volleytrack.db.models import Player, Track, User, Video
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.db.repositories.track_edits import non_undone_edits


def populate_tracks(
    db: Session,
    video: Video,
    storage: Storage,
    hidden_track_nos: set[int] | None = None,
    *,
    forget: set[int] | None = None,
    fresh: bool = False,
) -> int:
    """Bring the track rows in line with the raw tracks and the edit log.

    Whether a track is hidden follows from the log (deleted / restored), else from
    ``hidden_track_nos`` (referees found by postprocess); without that set, tracks keep
    their state, except those in ``forget`` (their edit was just undone). Assigned numbers
    are kept the same way. ``fresh`` drops everything known: the tracks are new ones.
    DE: Track-Zeilen an Roh-Tracks und Edit-Log angleichen. „Versteckt“ folgt aus dem Log,
    sonst aus ``hidden_track_nos``; ohne diese Menge bleibt der Zustand, außer bei
    ``forget`` (Edit gerade rückgängig gemacht). ``fresh``: neue Tracks, nichts übernehmen.
    """
    path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    if not path.exists():
        return 0
    table = pq.read_table(path, columns=["track_no", "frame_idx"])
    frames = table.column("frame_idx").to_numpy()
    state = replay(non_undone_edits(db, video.id))
    track_nos = state.track_nos(table.column("track_no").to_numpy(), frames)
    nos, index = np.unique(track_nos, return_inverse=True)
    first = np.full(len(nos), np.iinfo(np.int64).max)
    last = np.full(len(nos), -1)
    np.minimum.at(first, index, frames)
    np.maximum.at(last, index, frames)

    existing = {t.track_no: t for t in db.scalars(select(Track).where(Track.video_id == video.id))}
    present = set(nos.tolist())
    for no, track in existing.items():
        if fresh or no not in present:
            db.delete(track)
    if fresh:
        existing = {}
    db.flush()
    for no, frame_from, frame_to in zip(nos.tolist(), first.tolist(), last.tolist(), strict=True):
        track = existing.get(no)
        if track is None:
            track = Track(video_id=video.id, track_no=no, origin="raw", hidden=False)
            db.add(track)
        track.frame_from = frame_from
        track.frame_to = frame_to
        forgotten = no in (forget or set())
        auto_hidden = (
            no in hidden_track_nos
            if hidden_track_nos is not None
            else bool(track.hidden) and not forgotten
        )
        track.hidden = state.hidden.get(no, auto_hidden)
        if no in state.assigned:
            team_id, number = state.assigned[no]
            player = db.scalar(
                select(Player).where(
                    Player.owner_id == video.owner_id,
                    Player.team_id == team_id,
                    Player.number == number,
                )
            )
            if player is not None:
                track.player_id, track.team_id = player.id, player.team_id
                track.team_confidence = 1.0
        elif forgotten:
            track.player_id = None
    db.commit()
    return len(nos)


def track_frames(db: Session, video: Video, storage: Storage, track_nos: list[int]) -> list[int]:
    """All frames in which the given tracks are seen (one entry per track and frame).

    DE: Alle Frames, in denen die Tracks gesehen werden (ein Eintrag je Track und Frame).
    """
    path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    if not path.exists():
        return []
    table = pq.read_table(path, columns=["track_no", "frame_idx"])
    frames = table.column("frame_idx").to_numpy()
    state = replay(non_undone_edits(db, video.id))
    nos = state.track_nos(table.column("track_no").to_numpy(), frames)
    return frames[np.isin(nos, track_nos)].tolist()


def list_tracks(db: Session, user: User, video_id: str) -> list[Track] | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    return list(
        db.scalars(select(Track).where(Track.video_id == video_id).order_by(Track.track_no))
    )
