"""Video services: upload, streaming paths, frame/thumb.

DE: Video-Services: Upload, Streaming-Pfade, Frame/Thumb.
"""

from __future__ import annotations

from pathlib import Path
from typing import BinaryIO

from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.ingest import ffprobe
from volleytrack.db.models import Job, User, Video, new_uuid
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import videos as videos_repo


def original_key(video: Video) -> str:
    ext = Path(video.original_filename).suffix
    return f"{video.storage_dir}/original{ext}"


def proxy_key(video: Video) -> str:
    return f"{video.storage_dir}/proxy.mp4"


def thumb_key(video: Video) -> str:
    return f"{video.storage_dir}/thumb.jpg"


def upload_video(
    db: Session,
    user: User,
    storage: Storage,
    *,
    event_id: str,
    filename: str,
    fileobj: BinaryIO,
) -> Video | None:
    """Stream an uploaded file into Storage, create the video row and a proxy job."""
    if events_repo.get_event(db, user.id, event_id) is None:
        return None

    video_id = new_uuid()
    storage_dir = f"users/{user.id}/events/{event_id}/videos/{video_id}"
    ext = Path(filename).suffix
    key = f"{storage_dir}/original{ext}"

    with storage.open(key, "wb") as out:
        while chunk := fileobj.read(1024 * 1024):
            out.write(chunk)

    size_bytes = storage.path_for(key).stat().st_size
    metadata: dict = {}
    try:
        meta = ffprobe(storage.path_for(key))
        metadata = {
            "duration_s": meta.duration_s,
            "fps": meta.fps,
            "width": meta.width,
            "height": meta.height,
            "codec": meta.codec,
        }
    except Exception:  # noqa: BLE001 - non-video uploads still get stored and queued
        metadata = {}

    video = videos_repo.create_video(
        db,
        user.id,
        event_id=event_id,
        id=video_id,
        storage_dir=storage_dir,
        original_filename=filename,
        size_bytes=size_bytes,
        **metadata,
    )
    db.add(Job(owner_id=user.id, video_id=video_id, kind="proxy", status="queued"))
    db.commit()
    db.refresh(video)
    return video


def list_videos(db: Session, user: User, event_id: str) -> list[Video] | None:
    if events_repo.get_event(db, user.id, event_id) is None:
        return None
    return videos_repo.list_videos(db, user.id, event_id)


def get_video(db: Session, user: User, video_id: str) -> Video | None:
    return videos_repo.get_video(db, user.id, video_id)


def update_video(db: Session, user: User, video_id: str, **fields) -> Video | None:
    return videos_repo.update_video(db, user.id, video_id, **fields)


def delete_video(db: Session, user: User, storage: Storage, video_id: str) -> bool:
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return False
    storage.delete_tree(video.storage_dir)
    return videos_repo.delete_video(db, user.id, video_id)


def delete_media(db: Session, user: User, storage: Storage, video_id: str) -> Video | None:
    """Remove the media files but keep statistics (SPEC §4.2)."""
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    for key in (
        original_key(video),
        proxy_key(video),
        thumb_key(video),
        f"{video.storage_dir}/calib_frame.jpg",
    ):
        if storage.exists(key):
            storage.delete_tree(key)
    video.media_deleted = True
    db.commit()
    db.refresh(video)
    return video


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        return path.stat().st_size
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def storage_usage(db: Session, user: User, storage: Storage) -> dict:
    """Per-event storage usage (SPEC §9.8)."""
    result: list[dict] = []
    total = 0
    for event in events_repo.list_events(db, user.id):
        videos = videos_repo.list_videos(db, user.id, event.id)
        size = sum(_dir_size(storage.path_for(video.storage_dir)) for video in videos)
        total += size
        result.append(
            {"event_id": event.id, "title": event.title, "size_bytes": size, "videos": len(videos)}
        )
    return {"total_bytes": total, "events": result}
