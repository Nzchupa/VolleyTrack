"""Overlay, positions, tracks and thumbnail endpoints (SPEC §6).

DE: Overlay-, Positions-, Track- und Thumbnail-Endpunkte (SPEC §6).
"""

from __future__ import annotations

from typing import Annotated

import pyarrow.parquet as pq
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.cv.stats import heatmap as compute_heatmap
from volleytrack.db.models import Track, User, Video
from volleytrack.db.session import get_db
from volleytrack.services import analysis as analysis_service
from volleytrack.services import identities as identities_service
from volleytrack.services import track_edits as track_edits_service
from volleytrack.services import tracks as tracks_service
from volleytrack.services import videos as videos_service

router = APIRouter(tags=["analysis"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


def _video_or_404(db: Session, user: User, video_id: str) -> Video:
    video = videos_service.get_video(db, user, video_id)
    if video is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return video


@router.get("/videos/{video_id}/overlay")
def overlay(
    video_id: str,
    from_s: float,
    to_s: float,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    kp: bool = False,
    all_people: bool = False,
):
    video = _video_or_404(db, user, video_id)
    data = analysis_service.overlay(
        storage,
        video,
        from_s=from_s,
        to_s=to_s,
        keypoints=kp,
        track_info=identities_service.track_info(db, storage, video),
        edits=track_edits_service.non_undone_edits(db, video.id),
        all_people=all_people,
    )
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tracks not ready")
    return data


@router.get("/videos/{video_id}/positions")
def positions(
    video_id: str,
    from_s: float,
    to_s: float,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    all_people: bool = False,
):
    video = _video_or_404(db, user, video_id)
    data = analysis_service.positions_window(
        storage,
        video,
        from_s=from_s,
        to_s=to_s,
        track_info=identities_service.track_info(db, storage, video),
        edits=track_edits_service.non_undone_edits(db, video.id),
        all_people=all_people,
    )
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "positions not ready")
    return data


@router.get("/videos/{video_id}/tracks")
def list_tracks(video_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    tracks = tracks_service.list_tracks(db, user, video_id)
    if tracks is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    video = _video_or_404(db, user, video_id)
    info = identities_service.track_info(db, storage, video)
    from volleytrack.db.models import Player

    player_ids = {t.player_id for t in tracks if t.player_id}
    numbers = (
        {p.id: p.number for p in db.scalars(select(Player).where(Player.id.in_(player_ids)))}
        if player_ids
        else {}
    )
    return [
        {
            "id": t.id,
            "track_no": t.track_no,
            "frame_from": t.frame_from,
            "frame_to": t.frame_to,
            "hidden": t.hidden,
            "team_id": t.team_id,
            "team_confidence": t.team_confidence,
            "player_id": t.player_id,
            "number": numbers.get(t.player_id),
            "identity": info.get(t.track_no, {}).get("identity"),
            "label": info.get(t.track_no, {}).get("label", f"#{t.track_no}"),
        }
        for t in tracks
    ]


@router.get("/videos/{video_id}/heatmap")
def video_heatmap(video_id: str, track_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    video = _video_or_404(db, user, video_id)
    positions_path = storage.path_for(f"{video.storage_dir}/positions.parquet")
    if not positions_path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "positions not ready")
    rows = pq.read_table(positions_path).to_pylist()
    track_rows = [row for row in rows if row["track_id"] == track_id]
    return {"heatmap": compute_heatmap(track_rows).tolist()}


@router.get("/tracks/{track_id}/thumb")
def track_thumb(
    track_id: str,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
    frame_idx: int | None = None,
):
    """The player cut out of the video: at the track's start, or nearest to ``frame_idx``."""
    track = db.scalar(
        select(Track)
        .join(Video, Track.video_id == Video.id)
        .where(Track.id == track_id, Video.owner_id == user.id)
    )
    if track is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "track not found")
    video = db.get(Video, track.video_id)
    data = analysis_service.track_thumb(
        storage,
        video,
        track_no=track.track_no,
        frame_idx=track.frame_from if frame_idx is None else frame_idx,
        cached=frame_idx is None,
        edits=track_edits_service.non_undone_edits(db, video.id),
    )
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "thumbnail not available")
    return Response(
        content=data, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"}
    )
