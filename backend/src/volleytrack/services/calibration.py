"""Calibration services (compute + persist the homography).

DE: Kalibrierungs-Services (Homographie berechnen und speichern).
"""

from __future__ import annotations

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.cv.geometry import (
    COURT_POINTS,
    estimate_homography,
    project_court_lines,
    reprojection_error_px,
    visible_polygon,
)
from volleytrack.db.models import Calibration, User
from volleytrack.db.repositories import videos as videos_repo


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


def save_calibration(
    db: Session,
    user: User,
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

    result = preview(points, width=width, height=height)
    calibration = db.scalar(select(Calibration).where(Calibration.video_id == video_id))
    if calibration is None:
        calibration = Calibration(
            video_id=video_id,
            frame_idx=frame_idx,
            points=points,
            homography=result["homography"],
            reprojection_error_px=result["reprojection_error_px"],
            visible_polygon=result["visible_polygon"],
            near_side_team_id=near_side_team_id,
        )
        db.add(calibration)
    else:
        calibration.frame_idx = frame_idx
        calibration.points = points
        calibration.homography = result["homography"]
        calibration.reprojection_error_px = result["reprojection_error_px"]
        calibration.visible_polygon = result["visible_polygon"]
        calibration.near_side_team_id = near_side_team_id

    video.status = "calibrated"
    db.commit()
    db.refresh(calibration)
    return calibration


def copy_calibration(
    db: Session, user: User, *, video_id: str, other_video_id: str
) -> Calibration | None:
    target = videos_repo.get_video(db, user.id, video_id)
    source = videos_repo.get_video(db, user.id, other_video_id)
    if target is None or source is None:
        return None
    source_cal = db.scalar(select(Calibration).where(Calibration.video_id == other_video_id))
    if source_cal is None:
        raise ValueError("source video is not calibrated")

    calibration = db.scalar(select(Calibration).where(Calibration.video_id == video_id))
    if calibration is None:
        calibration = Calibration(
            video_id=video_id,
            frame_idx=source_cal.frame_idx,
            points=source_cal.points,
            homography=source_cal.homography,
            reprojection_error_px=source_cal.reprojection_error_px,
            visible_polygon=source_cal.visible_polygon,
            near_side_team_id=source_cal.near_side_team_id,
        )
        db.add(calibration)
    else:
        calibration.frame_idx = source_cal.frame_idx
        calibration.points = source_cal.points
        calibration.homography = source_cal.homography
        calibration.reprojection_error_px = source_cal.reprojection_error_px
        calibration.visible_polygon = source_cal.visible_polygon
        calibration.near_side_team_id = source_cal.near_side_team_id

    target.status = "calibrated"
    db.commit()
    db.refresh(calibration)
    return calibration
