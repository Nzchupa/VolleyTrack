"""Rendered MP4 export jobs (SPEC §5.12): create, list, download, build overlay data.

The job row is a normal ``jobs`` row with ``kind = "export"``; its options live in a small
JSON sidecar next to the output (``exports/{job_id}.json``), so no schema change is needed.
DE: Gerenderte MP4-Export-Jobs. Der Job ist eine normale ``jobs``-Zeile (``kind =
"export"``); die Optionen liegen in einer JSON-Datei neben der Ausgabe.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.edits import replay
from volleytrack.cv.export_video import (
    BALL_TRAIL_FRAMES,
    OVERLAY_MODES,
    RESOLUTIONS,
    BallPoint,
    MapDot,
    OverlayBox,
    TrackStyle,
)
from volleytrack.cv.keypoints import compact as compact_keypoints
from volleytrack.cv.postprocess import fill_box_gaps, merge_estimated, read_estimated_boxes
from volleytrack.db.models import Event, Job, Rally, Team, User, Video
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import identities as identities_service
from volleytrack.services import track_edits as track_edits_service
from volleytrack.services.analysis import OVERLAY_MAX_GAP_S, is_player
from volleytrack.services.jobs import EXPORT_KIND
from volleytrack.services.videos import original_key, proxy_key


class ExportError(ValueError):
    """The export cannot be created (missing data or bad options); message is for the UI."""


def output_key(video: Video, job_id: str) -> str:
    return f"{video.storage_dir}/exports/{job_id}.mp4"


def options_key(video: Video, job_id: str) -> str:
    return f"{video.storage_dir}/exports/{job_id}.json"


def create_export(
    db: Session,
    user: User,
    storage: Storage,
    video_id: str,
    *,
    overlay: str = "boxes",
    labels: bool = True,
    minimap: bool = False,
    all_people: bool = False,
    ball: bool = True,
    resolution: str = "source",
    rally_id: str | None = None,
    from_s: float | None = None,
    to_s: float | None = None,
) -> Job | None:
    """Queue an export job for one video. ``None`` = video not found.

    The range is a rally, or ``from_s``–``to_s``, or the whole video. Frames are computed
    here from the CFR proxy fps, so the worker gets plain frame numbers.
    DE: Einen Export-Job für ein Video anlegen. Bereich = Ballwechsel, ``from_s``–``to_s``
    oder das ganze Video.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    if overlay not in OVERLAY_MODES:
        raise ExportError(f"unknown overlay: {overlay}")
    if resolution not in RESOLUTIONS:
        raise ExportError(f"unknown resolution: {resolution}")
    if video.media_deleted or not storage.exists(proxy_key(video)):
        raise ExportError("video media is not available")
    draws_tracks = overlay != "none" or labels
    if draws_tracks and not storage.exists(f"{video.storage_dir}/tracks_raw.parquet"):
        raise ExportError("video is not processed yet")
    if minimap and not storage.exists(f"{video.storage_dir}/positions.parquet"):
        raise ExportError("court positions are not ready (calibrate and process first)")

    fps = video.fps or 25.0
    frame_start, frame_end = 0, None
    if rally_id is not None:
        rally = db.scalar(
            select(Rally).where(
                Rally.id == rally_id, Rally.video_id == video.id, Rally.deleted.is_(False)
            )
        )
        if rally is None:
            raise ExportError("rally not found")
        frame_start, frame_end = rally.frame_start, rally.frame_end + 1
    elif from_s is not None or to_s is not None:
        start_s = max(0.0, from_s or 0.0)
        frame_start = round(start_s * fps)
        if to_s is not None:
            if to_s <= start_s:
                raise ExportError("empty time range")
            frame_end = round(to_s * fps)

    job = Job(owner_id=user.id, video_id=video.id, kind=EXPORT_KIND, status="queued")
    db.add(job)
    db.flush()
    options = {
        "overlay": overlay,
        "labels": labels,
        "minimap": minimap,
        "all_people": all_people,
        "ball": ball,
        "resolution": resolution,
        "frame_start": frame_start,
        "frame_end": frame_end,
        "rally_id": rally_id,
    }
    storage.save(options_key(video, job.id), json.dumps(options).encode())
    db.commit()
    db.refresh(job)
    return job


def load_options(storage: Storage, video: Video, job_id: str) -> dict:
    key = options_key(video, job_id)
    if not storage.exists(key):
        raise ValueError("export options missing")
    return json.loads(storage.path_for(key).read_text())


def options_or_empty(storage: Storage, video: Video, job_id: str) -> dict:
    try:
        return load_options(storage, video, job_id)
    except ValueError:
        return {}


def export_info(storage: Storage, video: Video, job: Job) -> dict:
    """Job fields plus the export options and output size, for the UI list."""
    options = options_or_empty(storage, video, job.id)
    path = storage.path_for(output_key(video, job.id))
    fps = video.fps or 25.0
    frame_end = options.get("frame_end")
    return {
        "id": job.id,
        "video_id": job.video_id,
        "status": job.status,
        "progress": job.progress,
        "stage": job.stage,
        "error": job.error,
        "created_at": job.created_at,
        "overlay": options.get("overlay"),
        "labels": options.get("labels"),
        "minimap": options.get("minimap"),
        "all_people": bool(options.get("all_people")),
        "ball": bool(options.get("ball", True)),
        "resolution": options.get("resolution"),
        "rally_id": options.get("rally_id"),
        "from_s": (options.get("frame_start") or 0) / fps,
        "to_s": frame_end / fps if frame_end is not None else video.duration_s,
        "size_bytes": path.stat().st_size if job.status == "done" and path.exists() else None,
    }


def list_exports(db: Session, user: User, storage: Storage, video_id: str) -> list[dict] | None:
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    jobs = db.scalars(
        select(Job)
        .where(Job.owner_id == user.id, Job.video_id == video.id, Job.kind == EXPORT_KIND)
        .order_by(Job.created_at.desc())
    ).all()
    # Reels are listed with the event (services/reels.py).
    # DE: Zusammenschnitte stehen beim Event (services/reels.py).
    return [
        export_info(storage, video, job)
        for job in jobs
        if "clips" not in options_or_empty(storage, video, job.id)
    ]


def export_file(db: Session, user: User, storage: Storage, job_id: str) -> tuple[Path, str] | None:
    """Path and download name of a finished export, owner-checked; ``None`` if unavailable."""
    job = db.scalar(
        select(Job).where(Job.id == job_id, Job.owner_id == user.id, Job.kind == EXPORT_KIND)
    )
    if job is None or job.status != "done":
        return None
    video = videos_repo.get_video(db, user.id, job.video_id)
    if video is None:
        return None
    path = storage.path_for(output_key(video, job.id))
    if not path.exists():
        return None
    if "clips" in options_or_empty(storage, video, job.id):
        event = db.get(Event, video.event_id)
        title = "".join(c if c.isalnum() or c in " -_.," else " " for c in event.title).strip()
        return path, f"{title or 'VolleyTrack'} - нарізка.mp4"
    return path, f"{Path(video.original_filename).stem}-overlay.mp4"


def delete_export_files(db: Session, storage: Storage, job: Job) -> None:
    """Remove the output and sidecar of an export job (when the job is removed)."""
    if job.kind != EXPORT_KIND:
        return
    video = db.get(Video, job.video_id)
    if video is None:
        return
    for key in (output_key(video, job.id), options_key(video, job.id)):
        if storage.exists(key):
            storage.delete_tree(key)


# A block of about a minute of overlay is in memory at a time; two hours at once took
# several gigabytes.
# DE: Etwa eine Minute Overlay ist gleichzeitig im Speicher; zwei Stunden auf einmal
# brauchten mehrere Gigabyte.
BLOCK_FRAMES = 1500


class FrameBlocks[T]:
    """Frame → items, loaded in blocks while the render moves forward.

    DE: Frame → Einträge, blockweise geladen, während das Rendern vorwärts läuft.
    """

    def __init__(self, load: Callable[[int, int], dict[int, list[T]]]) -> None:
        self._load = load
        self._blocks: dict[int, dict[int, list[T]]] = {}

    def get(self, frame: int) -> list[T] | None:
        no = frame // BLOCK_FRAMES
        if no not in self._blocks:
            # Keep the block before: its last frames may still be shown.
            # DE: Den Block davor behalten: seine letzten Frames werden evtl. noch gezeigt.
            self._blocks = {k: v for k, v in self._blocks.items() if k == no - 1}
            self._blocks[no] = self._load(no * BLOCK_FRAMES, (no + 1) * BLOCK_FRAMES)
        return self._blocks[no].get(frame)


def build_render_inputs(
    db: Session, storage: Storage, video: Video, options: dict
) -> tuple[FrameBlocks[OverlayBox], dict[int, TrackStyle], FrameBlocks[MapDot] | None]:
    """Overlay boxes, track styles and minimap dots for the export.

    Same data as the browser player: raw tracks with short gaps filled on read, labels
    number → slot → #raw, team colour from the team library.
    DE: Dieselben Daten wie im Browser-Player: Roh-Tracks mit gefüllten kurzen Lücken,
    Label Nummer → Slot → #Roh, Teamfarbe aus der Teambibliothek.
    """
    fps = video.fps or 25.0
    start = int(options.get("frame_start") or 0)
    end = options.get("frame_end")
    info = identities_service.track_info(db, storage, video)
    edits = track_edits_service.non_undone_edits(db, video.id)
    state = replay(edits)
    everyone = bool(options.get("all_people"))
    team_colors = {
        team.id: team.color_primary
        for team in db.scalars(select(Team).where(Team.owner_id == video.owner_id))
    }
    styles = {
        no: TrackStyle(label=meta["label"], color=team_colors.get(meta.get("team_id") or "", ""))
        for no, meta in info.items()
    }
    tracks_path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    estimated_path = storage.path_for(f"{video.storage_dir}/estimated_boxes.parquet")
    positions_path = storage.path_for(f"{video.storage_dir}/positions.parquet")
    # Frames outside the range are never shown (DE: Frames außerhalb werden nie gezeigt).
    limit = end if end is not None else float("inf")

    def load_boxes(first: int, stop: int) -> dict[int, list[OverlayBox]]:
        boxes: dict[int, list[OverlayBox]] = defaultdict(list)
        if not tracks_path.exists():
            return boxes
        max_gap = max(1, round(OVERLAY_MAX_GAP_S * fps))
        filters = [("frame_idx", ">=", first - max_gap), ("frame_idx", "<", stop + max_gap)]
        rows = state.renumber(pq.read_table(tracks_path, filters=filters).to_pylist())
        if not everyone:
            rows = [r for r in rows if is_player(info, int(r["track_no"]))]
        rows = fill_box_gaps(rows, max_gap_frames=max_gap)
        estimated = read_estimated_boxes(estimated_path, from_s=first / fps, to_s=stop / fps)
        if not everyone:
            estimated = [r for r in estimated if is_player(info, int(r["track_no"]))]
        for row in merge_estimated(rows, estimated):
            frame = int(row["frame_idx"])
            if not (max(first, start) <= frame < min(stop, limit)):
                continue
            boxes[frame].append(
                OverlayBox(
                    track_no=int(row["track_no"]),
                    x1=float(row["x1"]),
                    y1=float(row["y1"]),
                    x2=float(row["x2"]),
                    y2=float(row["y2"]),
                    interpolated=bool(row.get("interpolated")),
                    keypoints=compact_keypoints(row.get("kp")),
                )
            )
        return boxes

    resolved: dict[str, int | None] = {}

    def load_dots(first: int, stop: int) -> dict[int, list[MapDot]]:
        dots: dict[int, list[MapDot]] = defaultdict(list)
        filters = [("frame_idx", ">=", first), ("frame_idx", "<", stop)]
        for row in pq.read_table(positions_path, filters=filters).to_pylist():
            frame = int(row["frame_idx"])
            if not (start <= frame < limit):
                continue
            track_id = str(row["track_id"])
            if track_id not in resolved:
                resolved[track_id] = identities_service.resolve_track_no(track_id, edits)
            no = resolved[track_id]
            meta = info.get(no, {}) if no is not None else {}
            if meta.get("player") is False and not everyone:
                continue
            dots[frame].append(
                MapDot(
                    x_m=float(row["x_m"]),
                    y_m=float(row["y_m"]),
                    label=meta.get("label", ""),
                    color=team_colors.get(meta.get("team_id") or "", ""),
                )
            )
        return dots

    with_map = options.get("minimap") and positions_path.exists()
    return FrameBlocks(load_boxes), styles, FrameBlocks(load_dots) if with_map else None


def ball_points(storage: Storage, video: Video, options: dict) -> dict[int, BallPoint] | None:
    """Ball positions for the export's frame range (None if off or no ball pass).

    DE: Ballpositionen für den Exportbereich (None, wenn aus oder kein Ball-Durchlauf).
    """
    if not options.get("ball", True):
        return None
    path = storage.path_for(f"{video.storage_dir}/ball_track.parquet")
    if not path.exists():
        return None
    start = int(options.get("frame_start") or 0)
    end = options.get("frame_end")
    points: dict[int, BallPoint] = {}
    for row in pq.read_table(path).to_pylist():
        frame = int(row["frame_idx"])
        # A trail reaches back a few frames before the range start.
        # DE: Die Spur reicht ein paar Frames vor den Bereichsanfang zurück.
        if frame < start - BALL_TRAIL_FRAMES or (end is not None and frame >= end):
            continue
        points[frame] = BallPoint(
            x=float(row["x_px"]), y=float(row["y_px"]), interpolated=bool(row["interpolated"])
        )
    return points


def audio_source(storage: Storage, video: Video) -> Path | None:
    """The original file for the sound track (the proxy has none), if still present."""
    key = original_key(video)
    return storage.path_for(key) if storage.exists(key) else None
