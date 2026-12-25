"""Rally CRUD and population services.

DE: Rally-CRUD- und Befüllungs-Services.
"""

from __future__ import annotations

import json
from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Event, Rally, RallyReview, User, Video
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import jobs as jobs_service

POINT_SOURCES = ("manual", "auto")
# ``Rally.source``: found by the pipeline, found but corrected by the owner, or added by
# the owner. Only "auto" rows are replaced by a new detection.
# DE: Gefunden („auto“), gefunden und vom Besitzer korrigiert („edited“) oder von ihm
# angelegt („manual“). Nur „auto“ wird durch eine neue Erkennung ersetzt.
EDITED = "edited"


def get_rally(db: Session, user: User, rally_id: str) -> Rally | None:
    return db.scalar(
        select(Rally)
        .join(Video, Rally.video_id == Video.id)
        .where(Rally.id == rally_id, Video.owner_id == user.id)
    )


def list_rallies(db: Session, user: User, video_id: str) -> list[Rally] | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    return list(
        db.scalars(
            select(Rally)
            .where(Rally.video_id == video_id, Rally.deleted.is_(False))
            .order_by(Rally.frame_start)
        )
    )


def ball_hints(db: Session, user: User, storage: Storage, video_id: str) -> dict[str, dict]:
    """Ball hints per rally id from the last stats run (empty when there is no ball pass).

    DE: Ball-Hinweise pro Ballwechsel-ID aus dem letzten Statistiklauf.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return {}
    path = storage.path_for(f"{video.storage_dir}/ball_hints.json")
    if not path.exists():
        return {}
    data = json.loads(path.read_text())
    return {key: value for key, value in data.items() if value}


def create_rally(
    db: Session,
    user: User,
    storage: Storage,
    *,
    video_id: str,
    frame_start: int,
    frame_end: int,
    point_team_id: str | None = None,
) -> Rally | None:
    """Add a rally the program missed; what happened in it is worked out in the background.

    DE: Einen übersehenen Ballwechsel anlegen; was darin geschah, wird im Hintergrund ermittelt.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    if frame_end <= frame_start:
        raise ValueError("frame_end must be after frame_start")
    rally = Rally(video_id=video_id, frame_start=frame_start, frame_end=frame_end, source="manual")
    if point_team_id is not None:
        check_event_team(db, rally, point_team_id)
        rally.point_team_id, rally.point_source = point_team_id, "manual"
    db.add(rally)
    jobs_service.add_stats_job(db, storage, video)
    db.commit()
    db.refresh(rally)
    return rally


def update_rally(
    db: Session, user: User, storage: Storage, rally_id: str, **fields
) -> Rally | None:
    """Change rally boundaries, point winner, serving team or set-start override.

    Setting ``point_team_id`` / ``serving_team_id`` by hand marks its source 'manual';
    clearing it clears the source. Teams must be the event's team A or B. New boundaries also
    ask for new actions; everything else is derived on read.
    DE: Grenzen, Punktgewinner, Aufschlagteam oder Satzbeginn ändern; von Hand gesetzte
    Werte bekommen die Quelle 'manual'. Teams müssen Team A oder B der Veranstaltung sein.
    Neue Grenzen brauchen auch neue Aktionen; alles andere wird beim Lesen abgeleitet.
    """
    rally = get_rally(db, user, rally_id)
    if rally is None:
        return None
    if fields.get("frame_end", rally.frame_end) <= fields.get("frame_start", rally.frame_start):
        raise ValueError("frame_end must be after frame_start")
    for key in ("point_team_id", "serving_team_id"):
        if fields.get(key) is not None:
            check_event_team(db, rally, fields[key])
    if "point_team_id" in fields:
        source = fields.pop("point_source", None) or "manual"
        if source not in POINT_SOURCES:
            raise ValueError("point_source must be 'manual' or 'auto'")
        rally.point_source = source if fields["point_team_id"] is not None else None
    fields.pop("point_source", None)
    if "serving_team_id" in fields:
        rally.serving_source = "manual" if fields["serving_team_id"] is not None else None
    before = _span(rally)
    for key, value in fields.items():
        setattr(rally, key, value)
    if _span(rally) != before:
        if rally.source == "auto":
            rally.source = EDITED
        _refresh(db, storage, rally)
    db.commit()
    db.refresh(rally)
    return rally


def _refresh(db: Session, storage: Storage, rally: Rally) -> None:
    video = db.get(Video, rally.video_id)
    if video is not None:
        jobs_service.add_stats_job(db, storage, video)


def check_event_team(db: Session, rally: Rally, team_id: str) -> None:
    video = db.get(Video, rally.video_id)
    event = db.get(Event, video.event_id) if video is not None else None
    if event is None or team_id not in (event.team_a_id, event.team_b_id):
        raise ValueError("team is not team A or B of this event")


def delete_rally(db: Session, user: User, storage: Storage, rally_id: str) -> bool:
    rally = get_rally(db, user, rally_id)
    if rally is None:
        return False
    # Its neighbours follow each other now: who serves next tells who won.
    # DE: Die Nachbarn folgen nun aufeinander: wer als Nächster aufschlägt, hat gewonnen.
    _refresh(db, storage, rally)
    # A found rally stays as a marker, or the next stats run would find it again.
    # DE: Ein gefundener Ballwechsel bleibt als Markierung, sonst käme er wieder.
    if rally.source == "manual":
        db.execute(delete(RallyReview).where(RallyReview.rally_id == rally.id))
        db.delete(rally)
    else:
        rally.deleted = True
    db.commit()
    return True


def _overlap_share(a: tuple[int, int], b: tuple[int, int], *, of: int | None = None) -> float:
    """Shared frames of two rallies as a share of ``of`` frames (default: the shorter one)."""
    shared = min(a[1], b[1]) - max(a[0], b[0])
    length = of if of is not None else min(a[1] - a[0], b[1] - b[0])
    return shared / max(length, 1)


SAME_RALLY_SHARE = 0.5


def populate_rallies(db: Session, video: Video, rallies: list) -> int:
    """Bring the auto rallies in line with a new detection, keeping the owner's work.

    - Rallies the owner made or whose bounds they moved stay as they are, and a detected
      rally on the same spot is dropped.
    - A rally the owner deleted stays deleted, so it is not found again.
    - An auto rally with a point winner, server or set start entered by hand takes over
      the bounds of the new rally on its spot. Without exactly one such rally it stays as
      it was, so the score never loses a point.
    - Other auto rallies found again keep their row, so what a screen has open stays there.
    DE: Auto-Ballwechsel an eine neue Erkennung angleichen, ohne Arbeit des Besitzers zu
    verlieren: Eigene und verschobene bleiben, gelöschte kommen nicht wieder, und
    Auto-Ballwechsel mit Eingaben übernehmen nur neue Grenzen oder bleiben unverändert.
    Andere wiedergefundene behalten ihre Zeile, damit Geöffnetes in der Oberfläche bleibt.
    """
    stored = list(db.scalars(select(Rally).where(Rally.video_id == video.id)))
    fixed = [r for r in stored if not r.deleted and r.source != "auto"]
    deleted = [r for r in stored if r.deleted]
    old_auto = [r for r in stored if not r.deleted and r.source == "auto"]

    new: list[tuple[int, int]] = []
    for rally in rallies:
        span = (rally.frame_start, rally.frame_end)
        if any(_overlap_share(span, _span(r)) > SAME_RALLY_SHARE for r in fixed):
            continue
        # Measured on the new rally: a long one that also covers a deleted piece is real.
        # DE: Am neuen Ballwechsel gemessen: ein langer, der ein gelöschtes Stück mit
        # überdeckt, ist echt.
        length = span[1] - span[0]
        if any(_overlap_share(span, _span(r), of=length) > SAME_RALLY_SHARE for r in deleted):
            continue
        new.append(span)

    reviewed = set(db.scalars(select(RallyReview.rally_id).where(RallyReview.video_id == video.id)))
    claims: dict[int | None, list[Rally]] = defaultdict(list)
    plain: list[tuple[Rally, int | None]] = []
    for prev in old_auto:
        shares = [_overlap_share(_span(prev), span) for span in new]
        best = max(range(len(new)), key=shares.__getitem__, default=None)
        if best is not None and shares[best] <= SAME_RALLY_SHARE:
            best = None
        if (
            prev.point_source == "manual"
            or prev.serving_source == "manual"
            or prev.set_start is not None
            or prev.id in reviewed
        ):
            claims[best].append(prev)
        else:
            plain.append((prev, best))
    for prev, best in plain:
        if best is None or best in claims:
            db.delete(prev)
        else:
            claims[best].append(prev)
    for index, claimed in claims.items():
        if index is not None and len(claimed) == 1:
            claimed[0].frame_start, claimed[0].frame_end = new[index]
        else:
            for prev in claimed:
                prev.source = EDITED
    for index, (frame_start, frame_end) in enumerate(new):
        if index not in claims:
            db.add(
                Rally(
                    video_id=video.id, frame_start=frame_start, frame_end=frame_end, source="auto"
                )
            )
    db.commit()
    return len(new)


def _span(rally: Rally) -> tuple[int, int]:
    return rally.frame_start, rally.frame_end
