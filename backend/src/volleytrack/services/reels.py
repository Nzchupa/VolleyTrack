"""One MP4 out of selected rallies and moments of an event (SPEC §5.12a).

A reel is an export job (``kind = "export"``) on the video of its first clip; the clips lie
in the JSON sidecar, so queue, cancel, download and clean-up work as for any export.
DE: Eine MP4 aus ausgewählten Ballwechseln und Momenten eines Events. Technisch ein
Export-Job am Video des ersten Ausschnitts; die Ausschnitte stehen im JSON daneben.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Job, User, Video
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import actions as actions_service
from volleytrack.services import notes as notes_service
from volleytrack.services import score as score_service
from volleytrack.services.jobs import EXPORT_KIND
from volleytrack.services.video_export import (
    ExportError,
    load_options,
    options_key,
    options_or_empty,
    output_key,
)
from volleytrack.services.videos import proxy_key

# The same air as "rallies only" in the player (frontend rallySpans.ts).
# DE: Dieselbe Luft wie bei „nur Ballwechsel“ im Player.
LEAD_S, TAIL_S = 1.0, 2.0
# A note is written after the thing happened (DE: Eine Notiz entsteht nach dem Geschehen).
NOTE_LEAD_S, NOTE_TAIL_S = 7.0, 3.0
# An action is shown with the touches that led to it and what came of it.
# DE: Eine Aktion mit den Berührungen davor und dem, was daraus wurde.
ACTION_LEAD_S, ACTION_TAIL_S = 4.0, 3.0

# Written into the picture, so in the language of the captions.
# DE: Steht im Bild, daher in der Sprache der Beschriftungen.
ACTION_NAMES = {
    "serve": "Подача",
    "ace": "Ейс",
    "reception": "Прийом",
    "set": "Пас",
    "attack": "Атака",
    "tip": "Скидка",
    "block": "Блок",
    "dig": "Захист",
    "over": "Переведення",
    "error": "Помилка",
}


def create_reel(
    db: Session,
    user: User,
    storage: Storage,
    event_id: str,
    *,
    rally_ids: Sequence[str],
    note_ids: Sequence[str],
    captions: bool,
    action_ids: Sequence[str] = (),
    **drawing,
) -> dict | None:
    notes = notes_service.event_notes(db, user, event_id)
    score = score_service.event_score(db, user, event_id)
    if notes is None or score is None:
        return None
    videos = videos_repo.list_videos(db, user.id, event_id)
    actions = _chosen_actions(db, user, storage, event_id, set(action_ids)) if action_ids else []
    clips = _clips(videos, score, notes, set(rally_ids), set(note_ids), actions)
    if not clips:
        raise ExportError("nothing selected")
    used = {clip["video_id"] for clip in clips}
    for video in videos:
        if video.id in used and (video.media_deleted or not storage.exists(proxy_key(video))):
            raise ExportError("video media is not available")
    if not captions:
        for clip in clips:
            clip["caption"] = []

    first = next(video for video in videos if video.id == clips[0]["video_id"])
    job = Job(owner_id=user.id, video_id=first.id, kind=EXPORT_KIND, status="queued")
    db.add(job)
    db.flush()
    storage.save(options_key(first, job.id), json.dumps({**drawing, "clips": clips}).encode())
    db.commit()
    db.refresh(job)
    return _info(storage, first, job)


def _chosen_actions(
    db: Session, user: User, storage: Storage, event_id: str, action_ids: set[str]
) -> list[tuple[actions_service.Action, str]]:
    """The chosen actions, each with its line of the caption (DE: mit ihrer Textzeile)."""
    match = actions_service.match_actions(db, user, event_id, storage)
    if match is None:
        return []
    score, actions = match
    won = {hit.id for hit in actions_service.winning_hits(score, actions).values()}
    out = []
    for action in actions:
        if action.id not in action_ids or action.kind not in ACTION_NAMES:
            continue
        team = teams_repo.get_team(db, user.id, action.team_id)
        parts = [
            ACTION_NAMES[action.kind],
            f"№{action.number}" if action.number is not None else None,
            team.name if team else None,
            "очко" if action.id in won else None,
        ]
        out.append((action, " · ".join(part for part in parts if part)))
    return out


def _clips(
    videos: list[Video],
    score: dict,
    notes: list[dict],
    rally_ids: set[str],
    note_ids: set[str],
    actions: Sequence[tuple[actions_service.Action, str]] = (),
) -> list[dict]:
    """The clips in the order of play; they never show the same moment twice.

    DE: Die Ausschnitte in Spielreihenfolge; kein Moment kommt doppelt vor.
    """
    titles = {r["id"]: _title(r, no) for no, r in enumerate(score["rallies"], start=1)}
    # A note inside a rally brings the whole rally (DE: bringt den ganzen Ballwechsel).
    wanted = rally_ids | {n["rally_id"] for n in notes if n["id"] in note_ids and n["rally_id"]}
    clips: list[dict] = []
    for video in videos:
        fps = video.fps or 25.0
        found = []
        for rally in score["rallies"]:
            if rally["video_id"] == video.id and rally["id"] in wanted:
                texts = [line for action, line in actions if action.rally_id == rally["id"]]
                texts += [n["text"] for n in notes if n["rally_id"] == rally["id"]]
                start = rally["frame_start"] - LEAD_S * fps
                end = rally["frame_end"] + TAIL_S * fps
                found.append((start, end, [titles[rally["id"]], *texts], None))
        for note in notes:
            if note["video_id"] == video.id and note["id"] in note_ids and not note["rally_id"]:
                start = note["frame_idx"] - NOTE_LEAD_S * fps
                end = note["frame_idx"] + NOTE_TAIL_S * fps
                found.append((start, end, ["", note["text"]], None))
        for action, line in actions:
            # An action of a chosen rally is in that clip (DE: ist schon in dessen Ausschnitt).
            if action.video_id == video.id and action.rally_id not in wanted:
                start = action.frame_idx - ACTION_LEAD_S * fps
                end = action.frame_idx + ACTION_TAIL_S * fps
                title = titles.get(action.rally_id or "", "")
                found.append((start, end, [title, line], action.frame_idx))
        limit = round(video.duration_s * fps) if video.duration_s else None
        shown_to = 0
        for start, end, caption, moment in sorted(found, key=lambda clip: clip[:2]):
            first, last = max(shown_to, round(start)), round(end)
            if limit is not None:
                last = min(last, limit)
            if moment is not None and shown_to and moment <= shown_to + fps:
                # The clip before shows the action or stops right before it: let it run on, a
                # clip of its own would begin when the action is over.
                # DE: Der vorige Ausschnitt zeigt die Aktion oder endet kurz davor: ihn
                # verlängern; ein eigener begänne erst, wenn die Aktion vorbei ist.
                clip = clips[-1]
                clip["frame_end"] = shown_to = max(shown_to, last)
                clip["seconds"] = (shown_to - clip["frame_start"]) / fps
                clip["caption"] += [c for c in caption if c and c not in clip["caption"]]
                continue
            if last <= first:
                # Already shown whole; keep its words (DE: schon gezeigt; Text behalten).
                if clips and clips[-1]["video_id"] == video.id:
                    clips[-1]["caption"] += caption[1:]
                continue
            shown_to = last
            clips.append(
                {
                    "video_id": video.id,
                    "frame_start": first,
                    "frame_end": last,
                    "seconds": (last - first) / fps,
                    "caption": caption,
                }
            )
    return clips


def _title(rally: dict, no: int) -> str:
    """What the scoreboard shows during the rally (DE: Anzeigetafel im Ballwechsel)."""
    points = rally.get("points_before")
    if points is None or rally.get("set_no") is None:
        return f"Розіграш {no}"
    return f"Розіграш {no} · Сет {rally['set_no']} · {points[0]}:{points[1]}"


def _info(storage: Storage, video: Video, job: Job) -> dict:
    options = load_options(storage, video, job.id)
    path = storage.path_for(output_key(video, job.id))
    return {
        "id": job.id,
        "status": job.status,
        "progress": job.progress,
        "stage": job.stage,
        "error": job.error,
        # SQLite forgets the time zone (DE: SQLite vergisst die Zeitzone).
        "created_at": job.created_at.replace(tzinfo=UTC),
        "clips": len(options["clips"]),
        "duration_s": sum(clip["seconds"] for clip in options["clips"]),
        "size_bytes": path.stat().st_size if job.status == "done" and path.exists() else None,
    }


def list_reels(db: Session, user: User, storage: Storage, event_id: str) -> list[dict] | None:
    """Newest first (DE: neueste zuerst)."""
    if events_repo.get_event(db, user.id, event_id) is None:
        return None
    videos = {video.id: video for video in videos_repo.list_videos(db, user.id, event_id)}
    jobs = db.scalars(
        select(Job)
        .where(Job.owner_id == user.id, Job.video_id.in_(videos), Job.kind == EXPORT_KIND)
        .order_by(Job.created_at.desc())
    )
    reels = [(videos[job.video_id], job) for job in jobs]
    return [
        _info(storage, video, job)
        for video, job in reels
        if "clips" in options_or_empty(storage, video, job.id)
    ]
