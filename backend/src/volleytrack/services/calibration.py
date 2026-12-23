"""Calibration services (compute + persist the homography).

DE: Kalibrierungs-Services (Homographie berechnen und speichern).
"""

from __future__ import annotations

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.geometry import (
    COURT_POINTS,
    estimate_homography,
    project_court_lines,
    reprojection_error_px,
    visible_polygon,
)
from volleytrack.db.models import Calibration, User, Video
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import track_edits as track_edits_service

MAX_ASPECT_DIFFERENCE = 0.02


def preview(points: dict, *, width: int, height: int) -> dict:
    """Compute homography/error/polygon/lines from named points (no persistence)."""
    names = list(points)
    image = np.float32([points[name] for name in names])
    court = np.float32([COURT_POINTS[name] for name in names])
    homography = estimate_homography(image, court)
    return {
        "homography": homography.tolist(),
        "reprojection_error_px": reprojection_error_px(homography, image, court),
        "visible_polygon": visible_polygon(homography, width, height).tolist(),
        "lines": project_court_lines(homography),
    }


def get_calibration(db: Session, user: User, video_id: str) -> Calibration | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    return db.scalar(select(Calibration).where(Calibration.video_id == video_id))


def _store(
    db: Session,
    user: User,
    storage: Storage,
    video: Video,
    *,
    frame_idx: int,
    points: dict,
    width: int,
    height: int,
    near_side_team_id: str | None,
) -> Calibration:
    """Save the calibration; a processed video keeps its status and is recomputed from it.

    DE: Kalibrierung speichern; ein verarbeitetes Video behält seinen Status und wird
    damit neu berechnet.
    """
    result = preview(points, width=width, height=height)
    calibration = db.scalar(select(Calibration).where(Calibration.video_id == video.id))
    changed = calibration is None or (
        calibration.frame_idx,
        calibration.homography,
        calibration.near_side_team_id,
    ) != (frame_idx, result["homography"], near_side_team_id)
    if calibration is None:
        calibration = Calibration(video_id=video.id)
        db.add(calibration)
    calibration.frame_idx = frame_idx
    calibration.points = points
    calibration.homography = result["homography"]
    calibration.reprojection_error_px = result["reprojection_error_px"]
    calibration.visible_polygon = result["visible_polygon"]
    calibration.near_side_team_id = near_side_team_id

    if storage.exists(f"{video.storage_dir}/tracks_raw.parquet"):
        # Positions, teams and stats all rest on the calibration.
        # DE: Positionen, Teams und Statistik beruhen auf der Kalibrierung.
        if changed:
            track_edits_service.enqueue_refresh(db, user, video_id=video.id)
    elif video.status != "processing":
        video.status = "calibrated"
    db.commit()
    db.refresh(calibration)
    return calibration


def save_calibration(
    db: Session,
    user: User,
    storage: Storage,
    *,
    video_id: str,
    frame_idx: int,
    points: dict,
    width: int,
    height: int,
    near_side_team_id: str | None,
) -> Calibration | None:
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    if near_side_team_id and teams_repo.get_team(db, user.id, near_side_team_id) is None:
        raise ValueError("team not found")
    return _store(
        db,
        user,
        storage,
        video,
        frame_idx=frame_idx,
        points=points,
        width=width,
        height=height,
        near_side_team_id=near_side_team_id,
    )


def copy_calibration(
    db: Session, user: User, storage: Storage, *, video_id: str, other_video_id: str
) -> Calibration | None:
    """Take over another video's calibration, scaled when the resolution differs.

    DE: Kalibrierung eines anderen Videos übernehmen, bei anderer Auflösung skaliert.
    """
    target = videos_repo.get_video(db, user.id, video_id)
    source = videos_repo.get_video(db, user.id, other_video_id)
    if target is None or source is None:
        return None
    source_cal = db.scalar(select(Calibration).where(Calibration.video_id == other_video_id))
    if source_cal is None:
        raise ValueError("source video is not calibrated")
    if not (source.width and source.height and target.width and target.height):
        raise ValueError("video size is not known yet")
    scale_x, scale_y = target.width / source.width, target.height / source.height
    if abs(scale_x / scale_y - 1.0) > MAX_ASPECT_DIFFERENCE:
        raise ValueError("the videos have different aspect ratios; calibrate this one by hand")

    frames = round((target.duration_s or 0.0) * (target.fps or 25.0))
    return _store(
        db,
        user,
        storage,
        target,
        frame_idx=min(source_cal.frame_idx, max(0, frames - 1)) if frames else 0,
        points={name: [x * scale_x, y * scale_y] for name, (x, y) in source_cal.points.items()},
        width=target.width,
        height=target.height,
        near_side_team_id=source_cal.near_side_team_id,
    )
