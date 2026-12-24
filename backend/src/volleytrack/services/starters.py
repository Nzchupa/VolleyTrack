"""Suggestions for the players at the start of a set: where they stand, their numbers (§5.6d).

A processed video already has tracks and numbers, so the answer is there at once. Any other
video gets a small job of its own that looks at the minute around the frame. Results are kept
in ``starters.json`` and are only shown: the owner's click (``services/anchors.py``) is what
counts.
DE: Vorschläge für die Spieler am Satzbeginn: wo sie stehen und welche Nummer sie tragen. Ein
verarbeitetes Video hat schon Tracks und Nummern, die Antwort ist sofort da. Sonst sieht ein
kleiner eigener Job die Minute um den Frame an. Ergebnisse stehen in ``starters.json`` und
werden nur gezeigt; es zählt der Klick des Besitzers.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage, write_text_atomic
from volleytrack.cv.appearance import Looks, read_looks, summarise
from volleytrack.cv.geometry import Court
from volleytrack.cv.rows import Rows
from volleytrack.cv.starters import (
    AT_FRAME_S,
    SAMPLES_PER_S,
    Starter,
    cut_window,
    find_starters,
    window_frames,
)
from volleytrack.cv.track import track_video
from volleytrack.db.models import Calibration, Event, Job, Lineup, Player, Track, User, Video
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import looks as looks_service
from volleytrack.services.calibration import court_map
from volleytrack.services.jobs import ACTIVE_STATUSES, STARTERS_KIND

STARTERS_FILE = "starters.json"
WORK_DIR = "starters_work"
MAX_KNOWN_NUMBERS = 14


def _load(storage: Storage, video: Video) -> dict[str, list[dict]]:
    path = storage.path_for(f"{video.storage_dir}/{STARTERS_FILE}")
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def _save(storage: Storage, video: Video, frame_idx: int, found: list[Starter] | None) -> None:
    """Keep the answer for a frame; None forgets it (DE: None vergisst die Antwort)."""
    known = _load(storage, video)
    known.pop(str(frame_idx), None)
    if found is not None:
        known[str(frame_idx)] = [asdict(starter) for starter in found]
    write_text_atomic(
        storage.path_for(f"{video.storage_dir}/{STARTERS_FILE}"), json.dumps(known, indent=1)
    )


def _jobs(db: Session, video: Video, frame_idx: int) -> list[Job]:
    """Search jobs for this frame, newest first (DE: Such-Jobs dieses Frames, neueste zuerst)."""
    jobs = db.scalars(
        select(Job)
        .where(Job.video_id == video.id, Job.kind == STARTERS_KIND)
        .order_by(Job.created_at.desc())
    )
    return [job for job in jobs if (job.checkpoint or {}).get("frame_idx") == frame_idx]


def get_suggestions(
    db: Session, user: User, storage: Storage, video_id: str, frame_idx: int
) -> dict | None:
    """What is known for a frame: state of the search, players found, numbers to offer.

    DE: Was zu einem Frame bekannt ist: Stand der Suche, gefundene Spieler, Nummern zur Wahl.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    job = next(iter(_jobs(db, video, frame_idx)), None)
    players = _load(storage, video).get(str(frame_idx))
    status = "none" if players is None else "ready"
    if job is not None and job.status in ACTIVE_STATUSES:
        status = job.status
    elif job is not None and job.status == "failed" and players is None:
        status = "failed"
    event = db.get(Event, video.event_id)
    teams = [t for t in (event.team_a_id, event.team_b_id) if t] if event else []
    return {
        "status": status,
        "progress": job.progress if job is not None and status == "running" else 0.0,
        "stage": job.stage if job is not None and status == "running" else None,
        "error": job.error if job is not None and status == "failed" else None,
        "players": players if status == "ready" and players else [],
        "known_numbers": {
            team_id: known_numbers(db, video, team_id, frame_idx) for team_id in teams
        },
    }


def known_numbers(db: Session, video: Video, team_id: str, frame_idx: int) -> list[int]:
    """Numbers this team has played with: the latest lineup first, then the most used.

    Lineups were entered or confirmed by the owner. The other numbers may have been read
    by the program, so they come last.
    DE: Nummern, mit denen dieses Team gespielt hat: zuerst die letzte Aufstellung, dann die
    häufigsten. Aufstellungen stammen vom Besitzer; die übrigen Nummern kann das Programm
    gelesen haben und stehen darum hinten.
    """
    numbers: dict[int, None] = {}
    lineups = db.scalars(
        select(Lineup)
        .join(Video, Video.id == Lineup.video_id)
        .join(Event, Event.id == Video.event_id)
        .where(
            Lineup.owner_id == video.owner_id,
            Lineup.team_id == team_id,
            ~((Lineup.video_id == video.id) & (Lineup.from_frame == frame_idx)),
        )
        # The match at hand first: its other sets are the best guess.
        # DE: Zuerst dieses Spiel: seine anderen Sätze sind der beste Tipp.
        .order_by(
            (Video.event_id == video.event_id).desc(),
            Event.date.desc().nulls_last(),
            Event.created_at.desc(),
            Video.order_index.desc(),
            Lineup.from_frame.desc(),
        )
    )
    for lineup in lineups:
        order = [lineup.zones[zone] for zone in sorted(lineup.zones)] + [lineup.libero]
        numbers |= dict.fromkeys(int(number) for number in order if number is not None)
    videos = func.count(func.distinct(Track.video_id))
    numbers |= dict.fromkeys(
        db.scalars(
            select(Player.number)
            .outerjoin(Track, Track.player_id == Player.id)
            .where(Player.team_id == team_id, Player.owner_id == video.owner_id)
            .group_by(Player.id)
            .order_by(videos.desc(), Player.number)
        )
    )
    return list(numbers)[:MAX_KNOWN_NUMBERS]


def request_suggestions(
    db: Session, user: User, storage: Storage, video_id: str, frame_idx: int
) -> dict | None:
    """Answer from the processed video at once, or queue a search; see ``get_suggestions``.

    DE: Sofort aus dem verarbeiteten Video antworten oder eine Suche einreihen.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    calibration = db.scalar(select(Calibration).where(Calibration.video_id == video_id))
    if calibration is None:
        raise ValueError("calibrate the court first")
    if frame_idx > round((video.duration_s or 0.0) * (video.fps or 25.0)):
        raise ValueError("the frame is after the end of the video")
    if not any(job.status in ACTIVE_STATUSES for job in _jobs(db, video, frame_idx)):
        found = from_processed(storage, video, court_map(calibration, video), frame_idx)
        if found is None and not storage.exists(f"{video.storage_dir}/proxy.mp4"):
            raise ValueError("the video file is not there")
        _save(storage, video, frame_idx, found)
        if found is None:
            db.add(
                Job(
                    owner_id=user.id,
                    video_id=video_id,
                    kind=STARTERS_KIND,
                    checkpoint={"frame_idx": frame_idx},
                )
            )
            db.commit()
    return get_suggestions(db, user, storage, video_id, frame_idx)


def from_processed(
    storage: Storage, video: Video, court: Court, frame_idx: int
) -> list[Starter] | None:
    """Players on the frame from the tracks of the last processing; None without them.

    DE: Spieler im Frame aus den Tracks der letzten Verarbeitung; None, wenn es keine gibt.
    """
    tracks_path = storage.path_for(f"{video.storage_dir}/tracks_raw.parquet")
    looks = read_looks(storage.path_for(f"{video.storage_dir}/{looks_service.LOOKS_FILE}"))
    if looks is None or not tracks_path.exists():
        return None
    fps = video.fps or 25.0
    first, last = window_frames(frame_idx, fps, round((video.duration_s or 0.0) * fps))
    first, last = _one_side(video, frame_idx, first, last)
    # Only the row groups of this stretch are read from a long match.
    # DE: Aus einem langen Spiel werden nur die Row-Groups dieses Stücks gelesen.
    rows = Rows.from_table(
        pq.read_table(tracks_path, filters=[("frame_idx", ">=", first), ("frame_idx", "<=", last)])
    )
    if not (np.abs(rows.column("frame_idx") - frame_idx) <= AT_FRAME_S * fps).any():
        return None
    return _starters(rows, _between(looks, first, last), court, frame_idx=frame_idx, fps=fps)


def search(
    storage: Storage,
    video: Video,
    court: Court,
    frame_idx: int,
    *,
    detect: Callable[[Path, Path, int], None],
    stop: type[Exception],
    progress: Callable[[int, int], None],
) -> int:
    """Look at the stretch around a frame of an unprocessed video and keep the answer.

    ``detect(video, folder, stride)`` runs the person detector. Returns how many players
    were found.
    DE: Das Stück um einen Frame eines unverarbeiteten Videos ansehen und die Antwort merken.
    ``detect`` führt den Personen-Detektor aus. Liefert die Zahl der gefundenen Spieler.
    """
    fps = video.fps or 25.0
    folder = storage.path_for(f"{video.storage_dir}/{WORK_DIR}")
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    try:
        first, last = window_frames(frame_idx, fps, round((video.duration_s or 0.0) * fps))
        first, last = _one_side(video, frame_idx, first, last)
        clip, tracks_path = folder / "window.mp4", folder / "tracks.parquet"
        start = cut_window(
            storage.path_for(f"{video.storage_dir}/proxy.mp4"), clip, first, last, fps=fps
        )
        stride = max(1, round(fps / SAMPLES_PER_S))
        detect(clip, folder / "detections", stride)
        track_video(folder / "detections", tracks_path, frame_rate=fps / stride, stride=stride)
        looks, _ = looks_service.look_at_people(
            storage, video, tracks_path, court, stop=stop, progress=progress, source=clip
        )
        found = _starters(
            Rows.read(tracks_path), looks, court, frame_idx=frame_idx - start, fps=fps
        )
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    _save(storage, video, frame_idx, found)
    return len(found)


def _one_side(video: Video, frame_idx: int, first: int, last: int) -> tuple[int, int]:
    """Cut the stretch at the owner's side switches: across one, the teams trade places.

    DE: Das Stück an den Seitenwechseln des Besitzers kappen: dahinter sind die Teams getauscht.
    """
    for switch in video.side_switches or []:
        if switch <= frame_idx:
            first = max(first, switch)
        else:
            last = min(last, switch - 1)
    return first, last


def _between(looks: Looks, first: int, last: int) -> Looks:
    inside = (looks.frame_idx >= first) & (looks.frame_idx <= last)
    return Looks(
        frame_idx=looks.frame_idx[inside],
        track_no=looks.track_no[inside],
        look=looks.look[inside],
        weight=looks.weight[inside],
        number=looks.number[inside],
        chance=looks.chance[inside],
    )


def _starters(
    rows: Rows, looks: Looks | None, court: Court, *, frame_idx: int, fps: float
) -> list[Starter]:
    seen = summarise(looks) if looks is not None else {}
    kept = looks_service.filter_with_looks(rows, court, fps, set(), seen).kept_rows
    return find_starters(kept, seen, court, frame_idx=frame_idx, fps=fps)
