"""Demo event: a drawn match that shows every screen without an own video (SPEC §5.14).

The worker draws the video and processes it like any other, only the people are found by
their colour instead of a model, so it works without a GPU and without model downloads.
Calibration, clicked players, tags and notes are what an owner would have entered.
DE: Demo-Event: ein gezeichnetes Spiel, das jeden Bildschirm ohne eigenes Video zeigt. Der
Worker zeichnet und verarbeitet es wie jedes andere, nur werden die Personen über die Farbe
gefunden: ohne GPU und ohne Modell-Download. Kalibrierung, angeklickte Spieler, Markierungen
und Notizen sind das, was ein Besitzer eingegeben hätte.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv import drawn_match
from volleytrack.cv.drawn_match import FPS, HEIGHT, WIDTH, Half, RallyPlan
from volleytrack.db.models import Event, Job, Team, User, Video, new_uuid
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import actions as actions_service
from volleytrack.services import anchors as anchors_service
from volleytrack.services import calibration as calibration_service
from volleytrack.services import events as events_service
from volleytrack.services import jobs as jobs_service
from volleytrack.services import notes as notes_service
from volleytrack.services import teams as teams_service
from volleytrack.services.videos import original_key

TITLE = "Демо-матч"
TEAMS = {"A": "Демо червоні", "B": "Демо сині"}
FILENAME = "demo.mp4"
PRESET = "balanced"
CLICK_FRAME = 20  # everybody stands still before the first serve

# One set in the making, 3:2, with a point for every way to score.
# DE: Ein laufender Satz, 3:2, mit jeder Art zu punkten.
PLANS = (
    RallyPlan("A", "A"),
    RallyPlan("A", "B"),
    RallyPlan("B", "A", out=True),
    RallyPlan("A", "A"),
    RallyPlan("A", "B"),
)
NOTES = {  # rally → text
    1: "Приклад нотатки: сині атакують з 4-ї зони, наш блок спізнюється",
    3: "Гарна подача і швидкий вихід в атаку",
}


def _match() -> Half:
    return drawn_match.play(list(PLANS), "A", drawn_match.LINEUPS[1])


def _marker_key(video: Video) -> str:
    return f"{video.storage_dir}/demo.json"


def is_demo(storage: Storage, video: Video) -> bool:
    return video.original_filename == FILENAME and storage.exists(_marker_key(video))


def draw(storage: Storage, video: Video, progress: Callable[[int, int], None]) -> None:
    """Write the original of the demo video, unless it is there (DE: Original zeichnen)."""
    path = storage.path_for(original_key(video))
    if path.exists():
        return
    # Under another name until complete: a stopped worker must not leave half a video.
    # DE: Bis zur Fertigstellung anderer Name: kein halbes Video nach einem Abbruch.
    unfinished = path.with_name("drawing.mp4")
    drawn_match.write_video(_match(), unfinished, numbers=True, progress=progress)
    unfinished.replace(path)
    video.size_bytes = path.stat().st_size


def create_demo(db: Session, user: User, storage: Storage) -> Event:
    """The user's demo event; a new one with its jobs when there is none.

    DE: Das Demo-Event des Nutzers; ein neues samt Jobs, wenn es keines gibt.
    """
    for video in db.scalars(
        select(Video).where(Video.owner_id == user.id, Video.original_filename == FILENAME)
    ):
        event = events_service.get_event(db, user, video.event_id)
        if event is not None and is_demo(storage, video):
            return event

    teams = {name: _team(db, user, name) for name in TEAMS}
    event = events_service.create_event(
        db, user, kind="match", title=TITLE, date=date.today(),
        team_a_id=teams["A"], team_b_id=teams["B"],
    )  # fmt: skip
    match = _match()
    video_id = new_uuid()
    video = videos_repo.create_video(
        db,
        user.id,
        event_id=event.id,
        id=video_id,
        storage_dir=f"users/{user.id}/events/{event.id}/videos/{video_id}",
        original_filename=FILENAME,
        size_bytes=0,
        duration_s=match.frames / FPS,
        fps=float(FPS),
        width=WIDTH,
        height=HEIGHT,
    )
    storage.save(_marker_key(video), json.dumps({"rallies": len(PLANS)}).encode())
    _owner_input(db, user, storage, video, match, teams)
    db.add(Job(owner_id=user.id, video_id=video_id, kind="proxy", status="queued"))
    db.commit()
    jobs_service.enqueue_process(db, user, video_id, PRESET)
    db.refresh(event)
    return event


def _team(db: Session, user: User, name: str) -> str:
    """The team of an earlier demo is used again (DE: Team einer früheren Demo wiederverwenden)."""
    found = db.scalar(select(Team).where(Team.owner_id == user.id, Team.name == TEAMS[name]))
    if found is None:
        color = drawn_match.HEX[name]
        found = teams_service.create_team(db, user, name=TEAMS[name], color_primary=color)
    return found.id


def _owner_input(
    db: Session, user: User, storage: Storage, video: Video, match: Half, teams: dict[str, str]
) -> None:
    calibration_service.save_calibration(
        db, user, storage, video_id=video.id, frame_idx=0,
        points=drawn_match.calibration_points(), width=WIDTH, height=HEIGHT,
        near_side_team_id=teams[match.near],
    )  # fmt: skip
    clicks = []
    for (_, number), path in match.paths.items():
        x_px, y_px, _ = drawn_match.STAND.project(*path[CLICK_FRAME])
        clicks.append({"x_px": x_px, "y_px": y_px, "number": number})
    anchors_service.save_anchors(
        db, user, storage, video_id=video.id, frame_idx=CLICK_FRAME, anchors=clicks
    )
    for i, rally in enumerate(match.rallies):
        winner, loser = rally.winner, "B" if rally.winner == "A" else "A"
        receiver = "B" if rally.server == "A" else "A"
        # Who does it follows from the zones: 1 serves, 6 receives, 4 attacks.
        # DE: Wer es tut, folgt aus den Zonen: 1 schlägt auf, 6 nimmt an, 4 greift an.
        tags = [
            (rally.serve_frame, "serve", rally.server, 1),
            (rally.serve_frame + round(1.2 * FPS), "reception", receiver, 6),
            (rally.landing_frame, "error", loser, 4)
            if PLANS[i].out
            else (rally.landing_frame, "attack", winner, 4),
        ]
        for frame, kind, team, zone in tags:
            actions_service.create_tag(
                db, user, video_id=video.id, frame_idx=int(frame), kind=kind,
                team_id=teams[team], number=rally.zones[team][zone],
            )  # fmt: skip
        if i in NOTES:
            notes_service.create_note(
                db, user, video_id=video.id, frame_idx=int(rally.landing_frame), text=NOTES[i]
            )
