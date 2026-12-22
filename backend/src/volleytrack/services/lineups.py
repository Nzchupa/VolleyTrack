"""Starting lineups and auto-numbering of player slots from them (SPEC §5.6b).

DE: Startaufstellungen und automatische Nummernvergabe an Spieler-Slots daraus.
"""

from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np
import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.lineup import match_slots_to_zones
from volleytrack.db.models import Lineup, Rally, Track, User, Video, new_uuid
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import identities as identities_service
from volleytrack.services import track_edits as track_edits_service

# Positions are averaged over this window around the lineup frame (people shuffle).
# DE: Positionen werden über dieses Fenster um den Aufstellungs-Frame gemittelt.
SAMPLE_WINDOW_S = 0.5
# Without a rally after the set start, take the formation this long after it.
# DE: Ohne Ballwechsel nach Satzbeginn die Formation so lange danach nehmen.
FALLBACK_DELAY_S = 1.0
ZONES = ("1", "2", "3", "4", "5", "6")


def list_lineups(db: Session, user: User, video_id: str) -> list[Lineup] | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    return list(
        db.scalars(
            select(Lineup)
            .where(Lineup.video_id == video_id, Lineup.owner_id == user.id)
            .order_by(Lineup.from_frame, Lineup.created_at)
        )
    )


def _validate_zones(zones: dict) -> dict[str, int]:
    clean: dict[str, int] = {}
    for zone, number in zones.items():
        if str(zone) not in ZONES:
            raise ValueError(f"unknown zone {zone!r}; use 1-6")
        if number is None or number == "":
            continue
        value = int(number)
        if not 1 <= value <= 99:
            raise ValueError("jersey numbers are 1-99")
        clean[str(zone)] = value
    if len(set(clean.values())) != len(clean):
        raise ValueError("a number appears in two zones")
    return clean


def save_lineup(
    db: Session,
    user: User,
    storage: Storage,
    *,
    video_id: str,
    team_id: str,
    from_frame: int,
    zones: dict,
    libero: int | None,
    replaces: str | None = None,
) -> tuple[Lineup, dict] | None:
    """Create or replace the lineup of (video, team, from_frame) and apply it.

    ``replaces`` is the lineup being edited: with a new team or start it is removed, so
    editing never leaves a second copy.

    DE: Aufstellung für (Video, Team, Start-Frame) anlegen oder ersetzen und anwenden.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None or teams_repo.get_team(db, user.id, team_id) is None:
        return None
    clean = _validate_zones(zones)
    lineup = db.scalar(
        select(Lineup).where(
            Lineup.video_id == video_id,
            Lineup.team_id == team_id,
            Lineup.from_frame == from_frame,
            Lineup.owner_id == user.id,
        )
    )
    if replaces is not None and (lineup is None or lineup.id != replaces):
        edited = db.scalar(
            select(Lineup).where(
                Lineup.id == replaces, Lineup.video_id == video_id, Lineup.owner_id == user.id
            )
        )
        if edited is not None:
            db.delete(edited)
    if lineup is None:
        lineup = Lineup(owner_id=user.id, video_id=video_id, team_id=team_id, from_frame=from_frame)
        db.add(lineup)
    lineup.zones = clean
    lineup.libero = libero
    db.commit()
    return lineup, apply_lineup(db, user, storage, video, lineup)


def delete_lineup(db: Session, user: User, lineup_id: str) -> bool:
    lineup = db.scalar(select(Lineup).where(Lineup.id == lineup_id, Lineup.owner_id == user.id))
    if lineup is None:
        return False
    db.delete(lineup)
    db.commit()
    return True


def reapply(
    db: Session, user: User, storage: Storage, lineup_id: str
) -> tuple[Lineup, dict] | None:
    """Apply a stored lineup again (e.g. after re-processing gave new tracks)."""
    lineup = db.scalar(select(Lineup).where(Lineup.id == lineup_id, Lineup.owner_id == user.id))
    video = videos_repo.get_video(db, user.id, lineup.video_id) if lineup else None
    if lineup is None or video is None:
        return None
    return lineup, apply_lineup(db, user, storage, video, lineup)


def lineup_frame(db: Session, video: Video, from_frame: int) -> int:
    """First rally start at or after ``from_frame``; else ``from_frame`` + 1 s.

    DE: Erster Ballwechselbeginn ab ``from_frame``; sonst ``from_frame`` + 1 s.
    """
    rally = db.scalar(
        select(Rally)
        .where(
            Rally.video_id == video.id,
            Rally.deleted.is_(False),
            Rally.frame_start >= from_frame,
        )
        .order_by(Rally.frame_start)
    )
    if rally is not None:
        return rally.frame_start
    return from_frame + round(FALLBACK_DELAY_S * (video.fps or 25.0))


def slot_positions_at(
    db: Session, storage: Storage, video: Video, frame: int, team_id: str
) -> dict[str, tuple[float, float]]:
    """Median court position of each slot of ``team_id`` around ``frame``.

    DE: Median-Feldposition jedes Slots von ``team_id`` um ``frame``.
    """
    path = storage.path_for(f"{video.storage_dir}/positions.parquet")
    if not path.exists():
        return {}
    half = round(SAMPLE_WINDOW_S * (video.fps or 25.0))
    rows = pq.read_table(
        path, filters=[("frame_idx", ">=", frame - half), ("frame_idx", "<=", frame + half)]
    ).to_pylist()
    identities = identities_service.load_identities(db, storage, video)
    edits = track_edits_service.non_undone_edits(db, video.id)
    tracks = {t.track_no: t for t in db.scalars(select(Track).where(Track.video_id == video.id))}

    # A slot belongs to the team most of its tracks were assigned to by jersey colour.
    # DE: Ein Slot gehört zu dem Team, dem die meisten seiner Tracks zugeordnet sind.
    slot_teams: dict[str, Counter] = defaultdict(Counter)
    for no, slot in identities.items():
        track = tracks.get(no)
        if track is not None:
            slot_teams[slot][track.team_id] += 1

    samples: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for row in rows:
        no = identities_service.resolve_track_no(str(row["track_id"]), edits)
        slot = identities.get(no) if no is not None else None
        if slot is None or slot_teams[slot].most_common(1)[0][0] != team_id:
            continue
        samples[slot].append((float(row["x_m"]), float(row["y_m"])))
    return {
        slot: (float(np.median([p[0] for p in pts])), float(np.median([p[1] for p in pts])))
        for slot, pts in samples.items()
    }


def apply_lineup(db: Session, user: User, storage: Storage, video: Video, lineup: Lineup) -> dict:
    """Give each slot standing in a lineup zone at the set's first rally that zone's number.

    Returns ``{"frame", "slots": {slot: {"zone", "number"}}, "missing_zones"}``. Numbers go
    through ``assign_slot`` (logged, undoable per track); from a later set start only the
    tracks starting after it change (like a substitution).
    DE: Jeder Slot in einer Zone beim ersten Ballwechsel bekommt die Nummer dieser Zone.
    """
    frame = lineup_frame(db, video, lineup.from_frame)
    # The next set's lineup of this team owns the tracks from its start on.
    # DE: Die Aufstellung des nächsten Satzes gilt ab ihrem Start.
    next_start = db.scalar(
        select(Lineup.from_frame)
        .where(
            Lineup.video_id == video.id,
            Lineup.team_id == lineup.team_id,
            Lineup.from_frame > lineup.from_frame,
        )
        .order_by(Lineup.from_frame)
    )
    positions = slot_positions_at(db, storage, video, frame, lineup.team_id)
    slot_zone = match_slots_to_zones(positions)
    # The whole lineup is one undo step and one refresh.
    # DE: Die ganze Aufstellung ist ein Undo-Schritt und eine Neuberechnung.
    batch = new_uuid()
    result: dict[str, dict] = {}
    for slot, zone in sorted(slot_zone.items()):
        number = lineup.zones.get(str(zone))
        if number is None:
            continue
        identities_service.assign_slot(
            db,
            user,
            video_id=video.id,
            identity=slot,
            team_id=lineup.team_id,
            number=int(number),
            from_frame=lineup.from_frame or None,
            to_frame=next_start,
            storage=storage,
            batch=batch,
            refresh=False,
        )
        result[slot] = {"zone": zone, "number": int(number)}
    if result:
        track_edits_service.enqueue_refresh(db, user, video_id=video.id)
    matched_zones = {str(v["zone"]) for v in result.values()}
    return {
        "frame": frame,
        "slots": result,
        "missing_zones": [z for z in ZONES if z in lineup.zones and z not in matched_zones],
    }
