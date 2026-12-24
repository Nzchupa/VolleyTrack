"""Calibration services (compute + persist the homography).

DE: Kalibrierungs-Services (Homographie berechnen und speichern).
"""

from __future__ import annotations

import threading

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.court_lines import find_court, still_picture
from volleytrack.cv.geometry import (
    COURT_POINTS,
    MIN_LENS_POINTS,
    CourtFit,
    CourtMap,
    fit_court,
    project_court_lines,
    visible_polygon,
)
from volleytrack.db.models import Calibration, User, Video
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import track_edits as track_edits_service
from volleytrack.services.videos import proxy_key

MAX_ASPECT_DIFFERENCE = 0.02

# One search at a time: it keeps a processor core busy for several seconds.
# DE: Nur eine Suche gleichzeitig: sie belegt mehrere Sekunden lang einen Prozessorkern.
_search_lock = threading.Lock()


def _fit(points: dict, *, width: int | None, height: int | None) -> CourtFit:
    # float32 as before, so calibrations with 4 points come out the same to the last digit.
    # DE: float32 wie bisher: Kalibrierungen mit 4 Punkten bleiben exakt gleich.
    image = np.float32([points[name] for name in points])
    court = np.float32([COURT_POINTS[name] for name in points])
    return fit_court(image, court, width=width, height=height)


def court_map(calibration: Calibration, video: Video) -> CourtMap:
    """The picture ↔ floor mapping of a stored calibration, lens included.

    Fitted again from the clicked points, which are what the owner entered: a calibration
    saved before the lens correction gets it too, and nothing extra has to be stored. Use
    this instead of ``calibration.homography``, which is only valid together with its lens.
    DE: Abbildung Bild ↔ Boden einer gespeicherten Kalibrierung samt Linse, neu aus den
    geklickten Punkten berechnet: auch ältere Kalibrierungen bekommen die Linsenkorrektur,
    und nichts Zusätzliches wird gespeichert. ``calibration.homography`` allein genügt nicht.
    """
    if len(calibration.points) < MIN_LENS_POINTS:
        return CourtMap(np.array(calibration.homography))
    return _fit(calibration.points, width=video.width, height=video.height).court


def quality(points: dict, *, width: int | None, height: int | None) -> dict:
    """Mapping and errors of the points, as the API returns them.

    DE: Abbildung und Fehler der Punkte, wie die API sie liefert.
    """
    fit = _fit(points, width=width, height=height)
    lens = fit.court.lens
    return {
        "homography": fit.court.homography.tolist(),
        "lens": {"strength": lens.strength, "width": lens.width, "height": lens.height}
        if lens
        else None,
        "reprojection_error_px": fit.error_px,
        "error_cm": None if fit.error_m is None else 100.0 * fit.error_m,
        "point_errors": {
            name: {"error_cm": 100.0 * point.error_m, "used": point.used}
            for name, point in zip(points, fit.points, strict=True)
        },
    }


def preview(points: dict, *, width: int, height: int) -> dict:
    """Compute homography/error/polygon/lines from named points (no persistence)."""
    court = _fit(points, width=width, height=height).court
    return {
        **quality(points, width=width, height=height),
        "visible_polygon": visible_polygon(court, width, height).tolist(),
        "lines": project_court_lines(court),
    }


def suggest(
    db: Session, user: User, storage: Storage, *, video_id: str, frame_idx: int, points: dict
) -> dict | None:
    """Court points found from the painted lines, only proposed and never stored (§5.2a).

    DE: Aus den gemalten Linien gefundene Feldpunkte, nur vorgeschlagen, nie gespeichert.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    proxy = storage.path_for(proxy_key(video))
    if not proxy.exists():
        raise ValueError("proxy not ready")
    fps = video.fps or 25.0
    # The search takes several seconds and needs no database connection.
    # DE: Die Suche dauert mehrere Sekunden und braucht keine Datenbankverbindung.
    db.rollback()
    with _search_lock:
        picture = still_picture(proxy, frame_idx=frame_idx, fps=fps)
        found = None if picture is None else find_court(picture, points)
    return {"found": found is not None, "points": found.points if found else {}}


def describe(calibration: Calibration, video: Video) -> dict:
    """A stored calibration for the API (DE: gespeicherte Kalibrierung für die API)."""
    return {
        **quality(calibration.points, width=video.width, height=video.height),
        "video_id": calibration.video_id,
        "frame_idx": calibration.frame_idx,
        "points": calibration.points,
        "visible_polygon": calibration.visible_polygon,
        "near_side_team_id": calibration.near_side_team_id,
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
    # The proxy's size, as in ``court_map``, so both fit the same lens.
    # DE: Die Proxy-Größe wie in ``court_map``, damit beide dieselbe Linse schätzen.
    result = preview(points, width=video.width or width, height=video.height or height)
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


def same_shape(a: Video, b: Video) -> bool:
    """Both sizes are known and have the same aspect ratio (DE: gleiches Seitenverhältnis)."""
    if not (a.width and a.height and b.width and b.height):
        return False
    return abs(a.width * b.height / (a.height * b.width) - 1.0) <= MAX_ASPECT_DIFFERENCE


_SAME = object()


def copy_calibration(
    db: Session,
    user: User,
    storage: Storage,
    *,
    video_id: str,
    other_video_id: str,
    frame_idx: int | None = None,
    near_side_team_id: str | None | object = _SAME,
) -> Calibration | None:
    """Take over another video's calibration, scaled when the resolution differs.

    ``frame_idx``: a frame of this video that shows the calibrated view. Without it and
    without a near team those of the other video are taken.
    DE: Kalibrierung eines anderen Videos übernehmen, bei anderer Auflösung skaliert.
    ``frame_idx``: ein Frame dieses Videos mit der kalibrierten Ansicht.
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
    if not same_shape(source, target):
        raise ValueError("the videos have different aspect ratios; calibrate this one by hand")

    frames = round((target.duration_s or 0.0) * (target.fps or 25.0))
    wanted = source_cal.frame_idx if frame_idx is None else frame_idx
    return _store(
        db,
        user,
        storage,
        target,
        frame_idx=min(wanted, max(0, frames - 1)) if frames else 0,
        points={name: [x * scale_x, y * scale_y] for name, (x, y) in source_cal.points.items()},
        width=target.width,
        height=target.height,
        near_side_team_id=source_cal.near_side_team_id
        if near_side_team_id is _SAME
        else near_side_team_id,
    )
