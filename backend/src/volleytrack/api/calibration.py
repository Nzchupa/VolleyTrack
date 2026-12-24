"""Calibration endpoints (SPEC §6).

DE: Kalibrierungs-Endpunkte (SPEC §6).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from volleytrack.api import schemas
from volleytrack.core.auth import get_current_user
from volleytrack.core.storage import Storage, get_storage
from volleytrack.db.models import Calibration, User
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.db.session import get_db
from volleytrack.services import calibration as calibration_service

router = APIRouter(tags=["calibration"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
StorageDep = Annotated[Storage, Depends(get_storage)]


def _out(db: Session, user: User, calibration: Calibration) -> dict:
    video = videos_repo.get_video(db, user.id, calibration.video_id)
    assert video is not None  # the service has just checked the owner
    return calibration_service.describe(calibration, video)


@router.get("/videos/{video_id}/calibration", response_model=schemas.CalibrationOut)
def get_calibration(video_id: str, db: Db, user: CurrentUser):
    calibration = calibration_service.get_calibration(db, user, video_id)
    if calibration is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "calibration not found")
    return _out(db, user, calibration)


@router.put("/videos/{video_id}/calibration", response_model=schemas.CalibrationOut)
def save_calibration(
    video_id: str,
    payload: schemas.CalibrationSaveRequest,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
):
    try:
        calibration = calibration_service.save_calibration(
            db,
            user,
            storage,
            video_id=video_id,
            frame_idx=payload.frame_idx,
            points=payload.points,
            width=payload.width,
            height=payload.height,
            near_side_team_id=payload.near_side_team_id,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc
    if calibration is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return _out(db, user, calibration)


@router.post(
    "/videos/{video_id}/calibration/preview", response_model=schemas.CalibrationPreviewResponse
)
def preview_calibration(
    video_id: str, payload: schemas.CalibrationPreviewRequest, db: Db, user: CurrentUser
):
    if videos_repo.get_video(db, user.id, video_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    try:
        return calibration_service.preview(
            payload.points, width=payload.width, height=payload.height
        )
    except ValueError as exc:
        # Fewer than four points, or four of them on one line.
        # DE: Weniger als vier Punkte oder vier auf einer Linie.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc


@router.post("/videos/{video_id}/calibration/suggest", response_model=schemas.CalibrationSuggestion)
def suggest_calibration(
    video_id: str,
    payload: schemas.CalibrationSuggestRequest,
    db: Db,
    user: CurrentUser,
    storage: StorageDep,
):
    try:
        suggestion = calibration_service.suggest(
            db,
            user,
            storage,
            video_id=video_id,
            frame_idx=payload.frame_idx,
            points=payload.points,
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if suggestion is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return suggestion


@router.post(
    "/videos/{video_id}/calibration/copy-from/{other_video_id}",
    response_model=schemas.CalibrationOut,
)
def copy_calibration(
    video_id: str, other_video_id: str, db: Db, user: CurrentUser, storage: StorageDep
):
    try:
        calibration = calibration_service.copy_calibration(
            db, user, storage, video_id=video_id, other_video_id=other_video_id
        )
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if calibration is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "video not found")
    return _out(db, user, calibration)
