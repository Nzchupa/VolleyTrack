"""Check the videos of an event before the long run, and start them one after another.

DE: Die Videos eines Events vor dem langen Lauf prüfen und nacheinander starten.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import av
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv import preflight as cv_preflight
from volleytrack.cv.geometry import CourtMap
from volleytrack.db.models import Calibration, Event, Job, User, Video
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import calibration as calibration_service
from volleytrack.services import disk
from volleytrack.services import jobs as jobs_service
from volleytrack.services.videos import proxy_key

# Worse than this the calibration screen calls the points poor (SPEC §5.2).
# DE: Darüber nennt der Kalibrierbildschirm die Punkte schlecht.
POOR_CALIBRATION_CM = 40.0
# A calibration is taken over when at least this share of the video shows the same view.
# DE: Übernommen wird, wenn mindestens dieser Anteil des Videos dieselbe Ansicht zeigt.
MIN_SAME_VIEW = 0.5


@dataclass
class _Look:
    """A video with what was read from its file (DE: Video samt Gelesenem)."""

    video: Video
    calibration: Calibration | None
    court: CourtMap | None
    reason: str | None  # why it cannot start, before looking at the picture
    samples: list[cv_preflight.Sample] = field(default_factory=list)
    view: cv_preflight.View | None = None


def _reason(db: Session, storage: Storage, video: Video) -> str | None:
    if video.media_deleted:
        return "media_deleted"
    if not storage.exists(proxy_key(video)):
        return "unreadable" if video.status == "failed" else "preparing"
    busy = select(Job.id).where(
        Job.video_id == video.id,
        Job.kind.in_(["detect", "ball", "track"]),
        Job.status.in_(jobs_service.ACTIVE_STATUSES),
    )
    return "already_processing" if db.scalar(busy.limit(1)) else None


def _read(look: _Look, storage: Storage, *, wanted: bool) -> None:
    proxy = storage.path_for(proxy_key(look.video))
    fps = look.video.fps or 25.0
    try:
        if look.calibration and look.court:
            look.view = cv_preflight.calibrated_view(
                proxy, fps=fps, frame_idx=look.calibration.frame_idx, court=look.court
            )
        if wanted:
            look.samples = cv_preflight.take_samples(proxy, fps=fps)
    except (av.error.FFmpegError, OSError, ValueError):
        look.reason = "unreadable"
        return
    if wanted and not look.samples:
        look.reason = "unreadable"


def _near_team_after(event: Event, source: _Look) -> str | None:
    """Team on the near side when the source video ends: every marked switch swaps them.

    DE: Team auf der nahen Seite am Ende des Quellvideos: jeder Seitenwechsel tauscht.
    """
    near = source.calibration.near_side_team_id
    teams = [event.team_a_id, event.team_b_id]
    if near not in teams or len(source.video.side_switches or []) % 2 == 0:
        return near
    return teams[1 - teams.index(near)]


def _find_source(
    event: Event, looks: list[_Look], place: int
) -> tuple[dict, list[bool], cv_preflight.View] | None:
    """The calibration of another video of the event that fits this one, nearest first.

    DE: Die passende Kalibrierung eines anderen Videos des Events, die nächste zuerst.
    """
    target = looks[place]
    others = [i for i in range(len(looks)) if i != place]
    # Of two equally near ones the earlier: its end is where this video begins.
    # DE: Bei gleicher Nähe das frühere: an seinem Ende beginnt dieses Video.
    for i in sorted(others, key=lambda i: (abs(i - place), i)):
        source = looks[i]
        if source.view is None or not source.view.usable:
            continue
        if not calibration_service.same_shape(source.video, target.video):
            continue
        same = cv_preflight.matching(source.view, target.samples)
        if sum(same) / len(same) < MIN_SAME_VIEW:
            continue
        near = (
            _near_team_after(event, source) if i < place else source.calibration.near_side_team_id
        )
        proposal = {
            "video_id": source.video.id,
            "video_name": source.video.original_filename,
            "frame_idx": target.samples[same.index(True)].frame_idx,
            "near_side_team_id": near,
        }
        return proposal, same, source.view
    return None


def _finding(code: str, finding: cv_preflight.Finding | None) -> list[dict]:
    if finding is None:
        return []
    return [{"code": code, "share": finding.share, "at_s": finding.at_s}]


def _judge(event: Event, looks: list[_Look], place: int) -> dict:
    look = looks[place]
    video = look.video
    result = {
        "video_id": video.id,
        "name": video.original_filename,
        "processed": video.status == "processed",
        "reason": look.reason,
        "calibration": None,
        "warnings": [],
        "needed_bytes": disk.processing_bytes(video),
    }
    if look.reason:
        return result

    warnings = result["warnings"]
    if look.calibration is None:
        found = _find_source(event, looks, place)
        if found is None:
            other = any(item.calibration for item in looks)
            result["reason"] = "other_view" if other else "not_calibrated"
            return result
        result["calibration"], same, view = found
        near = result["calibration"]["near_side_team_id"]
    else:
        view, near = look.view, look.calibration.near_side_team_id
        same = (
            cv_preflight.matching(view, look.samples)
            if view and view.usable
            else [True] * len(look.samples)
        )
        fit = calibration_service.quality(
            look.calibration.points, width=video.width, height=video.height
        )
        if fit["error_cm"] is not None and fit["error_cm"] > POOR_CALIBRATION_CM:
            warnings.append({"code": "poor_calibration", "error_cm": fit["error_cm"]})
    warnings += _finding("camera_moved", cv_preflight.moved(look.samples, same))
    if view:
        warnings += _finding("dark", cv_preflight.dark(look.samples, view))
    if event.team_a_id and event.team_b_id and near is None:
        warnings.append({"code": "no_near_team"})
    return result


def check_event(
    db: Session, user: User, storage: Storage, event_id: str, *, video_id: str | None = None
) -> dict | None:
    """What stands in the way of processing the event's videos (or only one of them).

    Reads a few pictures per video, a few seconds in all, and changes nothing.
    DE: Was der Verarbeitung der Videos (oder nur eines Videos) im Weg steht. Liest wenige
    Bilder je Video, dauert einige Sekunden und ändert nichts.
    """
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    looks = []
    for video in videos_repo.list_videos(db, user.id, event_id):
        calibration = calibration_service.get_calibration(db, user, video.id)
        court = calibration_service.court_map(calibration, video) if calibration else None
        looks.append(_Look(video, calibration, court, _reason(db, storage, video)))

    places = [i for i, look in enumerate(looks) if video_id in (None, look.video.id)]
    # Views of the other videos are only needed when a calibration must be found.
    # DE: Ansichten der anderen Videos braucht es nur, um eine Kalibrierung zu finden.
    searching = any(looks[i].calibration is None and not looks[i].reason for i in places)
    # Another video may lend its calibration while it is being processed itself.
    # DE: Ein Video darf seine Kalibrierung verleihen, während es selbst verarbeitet wird.
    readable = [
        (look, i in places and not look.reason)
        for i, look in enumerate(looks)
        if look.reason in (None, "already_processing")
        and ((i in places and not look.reason) or (searching and look.calibration))
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda item: _read(item[0], storage, wanted=item[1]), readable))

    return {
        "disk": disk.free_space(storage),
        "teams_missing": event.kind == "match" and not (event.team_a_id and event.team_b_id),
        "videos": [_judge(event, looks, i) for i in places],
    }


class CannotStart(Exception):
    """A video of the request cannot be processed now; the text says why.

    DE: Ein Video der Anfrage kann jetzt nicht verarbeitet werden; der Text sagt warum.
    """


@dataclass(frozen=True)
class Source:
    """Calibration to take over before the start (DE: vor dem Start zu übernehmen)."""

    video_id: str
    frame_idx: int
    near_side_team_id: str | None


def start_event(
    db: Session,
    user: User,
    storage: Storage,
    event_id: str,
    *,
    preset: str,
    wanted: dict[str, Source | None],
) -> int | None:
    """Queue the wanted videos in match order; nothing is queued when one cannot start.

    DE: Die gewünschten Videos in Spielreihenfolge einreihen; kann eines nicht starten,
    wird keines eingereiht.
    """
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    all_videos = videos_repo.list_videos(db, user.id, event_id)
    known = {video.id: video for video in all_videos}
    if not wanted.keys() <= known.keys():
        raise CannotStart("video not found")
    videos = [video for video in all_videos if video.id in wanted]
    copies: dict[str, Source] = {}
    for video in videos:
        source = wanted[video.id]
        reason = _reason(db, storage, video)
        if reason == "already_processing":
            raise CannotStart("video is already being processed")
        if reason:
            raise CannotStart("proxy is not ready")
        if calibration_service.get_calibration(db, user, video.id):
            continue  # its own calibration wins (DE: die eigene Kalibrierung gilt)
        if (
            source is None
            or source.video_id not in known
            or not calibration_service.get_calibration(db, user, source.video_id)
        ):
            raise CannotStart("video is not calibrated")
        if not calibration_service.same_shape(video, known[source.video_id]):
            raise CannotStart("the videos have different aspect ratios; calibrate this one by hand")
        if source.near_side_team_id not in (None, event.team_a_id, event.team_b_id):
            raise CannotStart("team not found")
        copies[video.id] = source
    for video_id, source in copies.items():
        calibration_service.copy_calibration(
            db,
            user,
            storage,
            video_id=video_id,
            other_video_id=source.video_id,
            frame_idx=source.frame_idx,
            near_side_team_id=source.near_side_team_id,
        )
    jobs_service.enqueue_process_all(db, user, [video.id for video in videos], preset)
    return len(videos)
