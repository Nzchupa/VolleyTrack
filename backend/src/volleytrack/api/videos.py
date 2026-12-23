"""Video endpoints: upload, CRUD, streaming, frame/thumb (SPEC §6).

DE: Video-Endpunkte: Upload, CRUD, Streaming, Frame/Thumb (SPEC §6).
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.api import schemas
from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.cv.detect import PRESETS
from volleytrack.cv.ingest import extract_frame
from volleytrack.db.models import Calibration, User
from volleytrack.db.session import get_db
from volleytrack.services import anchors as anchors_service
from volleytrack.services import cloud as cloud_service
from volleytrack.services import jobs as jobs_service
from volleytrack.services import videos as videos_service

router = APIRouter(tags=["videos"])

ALREADY_PROCESSING = "video is already being processed"

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


def _get_video_or_404(db: Session, user: User, video_id: str):
    video = videos_service.get_video(db, user, video_id)
    if video is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return video


@router.post(
    "/events/{event_id}/videos",
    response_model=schemas.VideoOut,
    status_code=status.HTTP_201_CREATED,
)
def upload_video(event_id: str, file: UploadFile, db: Db, user: CurrentUser, storage: StorageDep):
    video = videos_service.upload_video(
        db,
        user,
        storage,
        event_id=event_id,
        filename=file.filename or "video",
        fileobj=file.file,
    )
    if video is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return video


@router.get("/events/{event_id}/videos", response_model=list[schemas.VideoOut])
def list_videos(event_id: str, db: Db, user: CurrentUser):
    videos = videos_service.list_videos(db, user, event_id)
    if videos is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "event not found")
    return videos


@router.get("/videos/{video_id}", response_model=schemas.VideoOut)
def get_video(video_id: str, db: Db, user: CurrentUser):
    return _get_video_or_404(db, user, video_id)


@router.patch("/videos/{video_id}", response_model=schemas.VideoOut)
def update_video(video_id: str, payload: schemas.VideoUpdate, db: Db, user: CurrentUser):
    video = videos_service.update_video(
        db, user, video_id, **payload.model_dump(exclude_unset=True)
    )
    if video is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return video


@router.put("/videos/{video_id}/side-switches", response_model=schemas.VideoOut)
def set_side_switches(
    video_id: str, payload: schemas.SideSwitches, db: Db, user: CurrentUser, storage: StorageDep
):
    """Frames where the teams change halves; a processed video is recomputed."""
    try:
        video = anchors_service.set_side_switches(db, user, storage, video_id, payload.frames)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if video is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return video


@router.delete("/videos/{video_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_video(video_id: str, db: Db, user: CurrentUser, storage: StorageDep) -> None:
    if not videos_service.delete_video(db, user, storage, video_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")


@router.delete("/videos/{video_id}/media", response_model=schemas.VideoOut)
def delete_media(video_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    video = videos_service.delete_media(db, user, storage, video_id)
    if video is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return video


@router.get("/videos/{video_id}/stream")
def stream_video(video_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    video = _get_video_or_404(db, user, video_id)
    path = storage.path_for(videos_service.proxy_key(video))
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "proxy not ready")
    return FileResponse(path, media_type="video/mp4")


@router.get("/videos/{video_id}/thumb")
def thumb(video_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    video = _get_video_or_404(db, user, video_id)
    path = storage.path_for(videos_service.thumb_key(video))
    if not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "thumb not ready")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/videos/{video_id}/frame")
def frame(
    video_id: str,
    idx: Annotated[int, Query(ge=0)],
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
):
    video = _get_video_or_404(db, user, video_id)
    proxy = storage.path_for(videos_service.proxy_key(video))
    if not proxy.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "proxy not ready")
    # Per-request temp file: a shared calib_frame.jpg raced when the browser asked for
    # several frames at once (one response could carry another request's frame).
    # DE: Temporäre Datei pro Anfrage; eine gemeinsame Datei führte zu Wettläufen.
    with tempfile.TemporaryDirectory(prefix="vt-frame-") as tmp:
        out = Path(tmp) / "frame.jpg"
        try:
            extract_frame(proxy, out, frame_idx=idx, fps=video.fps or 25.0)
        except IndexError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "frame not found") from exc
        content = out.read_bytes()
    return Response(content=content, media_type="image/jpeg")


def _check_preset(preset: str) -> None:
    """Unknown presets are a client error; the cloud one also needs Modal set up (D39).

    DE: Unbekannte Presets sind ein Client-Fehler; Cloud braucht zusätzlich Modal.
    """
    if preset not in PRESETS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"unknown preset: {preset}")
    if PRESETS[preset].cloud:
        cloud = cloud_service.cloud_status()
        if not cloud["ready"]:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"cloud is not set up: {cloud['problem']}"
            )


@router.get("/videos/{video_id}/cloud-estimate")
def cloud_estimate(video_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    """Modal status and a rough time/cost of the cloud preset for this video (D39).

    DE: Modal-Status und grobe Zeit/Kosten des Cloud-Presets für dieses Video.
    """
    video = _get_video_or_404(db, user, video_id)
    return cloud_service.video_estimate(storage, video)


@router.post("/videos/{video_id}/process", status_code=status.HTTP_202_ACCEPTED)
def process_video(video_id: str, payload: schemas.ProcessRequest, db: Db, user: CurrentUser):
    """Enqueue the detect → track → postprocess → stats chain (SPEC §6)."""
    video = _get_video_or_404(db, user, video_id)
    _check_preset(payload.preset)
    if video.status == "imported":
        raise HTTPException(status.HTTP_409_CONFLICT, "proxy is not ready")
    if db.scalar(select(Calibration).where(Calibration.video_id == video_id)) is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "video is not calibrated")
    try:
        jobs_service.enqueue_process(db, user, video_id, payload.preset)
    except jobs_service.AlreadyProcessing as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, ALREADY_PROCESSING) from exc
    return {"queued": True}


@router.post("/videos/{video_id}/ball", status_code=status.HTTP_202_ACCEPTED)
def find_ball(video_id: str, payload: schemas.ProcessRequest, db: Db, user: CurrentUser):
    """Enqueue only ball → stats for a processed video (adds the ball to old videos).

    DE: Nur Ball → Statistik für ein verarbeitetes Video anlegen.
    """
    video = _get_video_or_404(db, user, video_id)
    _check_preset(payload.preset)
    if video.status != "processed":
        raise HTTPException(status.HTTP_409_CONFLICT, "video is not processed")
    try:
        jobs_service.enqueue_ball(db, user, video_id, payload.preset)
    except jobs_service.AlreadyProcessing as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, ALREADY_PROCESSING) from exc
    return {"queued": True}
