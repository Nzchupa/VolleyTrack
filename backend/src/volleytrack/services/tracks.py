"""Track table population and listing.

DE: Befüllung und Auflistung der Track-Tabelle.
"""

from __future__ import annotations

from collections import defaultdict

import pyarrow.parquet as pq
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Track, User, Video
from volleytrack.db.repositories import videos as videos_repo


def populate_tracks(
    db: Session, video: Video, storage: Storage, hidden_track_nos: set[int] | None = None
) -> int:
    """Recreate the track rows, preserving assignments and marking referee tracks hidden."""
    path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    if not path.exists():
        return 0
    rows = pq.read_table(path).to_pylist()

    existing = {t.track_no: t for t in db.scalars(select(Track).where(Track.video_id == video.id))}
    db.execute(delete(Track).where(Track.video_id == video.id))

    hidden_set = hidden_track_nos or set()
    by_track: dict[int, list[dict]] = defaultdict(list)
    for row in rows:
        by_track[int(row["track_no"])].append(row)

    for track_no, track_rows in by_track.items():
        frames = [int(r["frame_idx"]) for r in track_rows]
        old = existing.get(track_no)
        hidden = (old.hidden if old else False) or track_no in hidden_set
        db.add(
            Track(
                video_id=video.id,
                track_no=track_no,
                frame_from=min(frames),
                frame_to=max(frames),
                origin="raw",
                player_id=old.player_id if old else None,
                team_id=old.team_id if old else None,
                team_confidence=old.team_confidence if old else None,
                hidden=hidden,
            )
        )
    db.commit()
    return len(by_track)


def list_tracks(db: Session, user: User, video_id: str) -> list[Track] | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    return list(
        db.scalars(select(Track).where(Track.video_id == video_id).order_by(Track.track_no))
    )
