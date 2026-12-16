"""Rendered MP4 export endpoints (SPEC §5.12).

DE: Endpunkte für den gerenderten MP4-Export (SPEC §5.12).
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import User
from volleytrack.db.session import get_db
from volleytrack.services import video_export as export_service

router = APIRouter(tags=["exports"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


class ExportCreate(BaseModel):
    overlay: Literal["boxes", "skeletons", "both", "none"] = "boxes"
    labels: bool = True
    minimap: bool = False
    all_people: bool = False
    ball: bool = True
    resolution: Literal["source", "720", "480"] = "source"
    rally_id: str | None = None
    from_s: float | None = None
    to_s: float | None = None


@router.post("/videos/{video_id}/exports", status_code=status.HTTP_201_CREATED)
def create_export(
    video_id: str, payload: ExportCreate, db: Db, user: CurrentUser, storage: StorageDep
) -> dict:
    try:
        job = export_service.create_export(db, user, storage, video_id, **payload.model_dump())
    except export_service.ExportError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    exports = export_service.list_exports(db, user, storage, video_id) or []
    return next(item for item in exports if item["id"] == job.id)


@router.get("/videos/{video_id}/exports")
def list_exports(video_id: str, db: Db, user: CurrentUser, storage: StorageDep) -> list[dict]:
    exports = export_service.list_exports(db, user, storage, video_id)
    if exports is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return exports


@router.get("/exports/{job_id}/download")
def download_export(job_id: str, db: Db, user: CurrentUser, storage: StorageDep):
    found = export_service.export_file(db, user, storage, job_id)
    if found is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "export not ready")
    path, filename = found
    return FileResponse(path, media_type="video/mp4", filename=filename)
