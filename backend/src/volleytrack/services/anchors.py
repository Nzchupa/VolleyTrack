"""Player anchors: players clicked on the calibration / set-start frame (SPEC §5.6c).

Saving a frame's anchors resolves each click to court metres, side of the net and team
(near side = the calibration's near-side team, far side = the other event team, unless
the owner chose a team), and derives the starting lineup of each team from the clicked
positions (zones 1–6). Processing uses the anchors through the worker.
DE: Spieler-Anker: auf dem Kalibrier-/Satzbeginn-Frame angeklickte Spieler. Beim
Speichern werden Feldposition, Netzseite und Team bestimmt und die Startaufstellung je
Team aus den Klickpositionen abgeleitet.
"""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.anchors import court_xy, lineup_zones, side_of
from volleytrack.cv.edits import replay
from volleytrack.cv.geometry import Court
from volleytrack.cv.lineup import match_slots_to_zones
from volleytrack.cv.sides import swapped_at
from volleytrack.db.models import (
    Calibration,
    Event,
    Lineup,
    Player,
    PlayerAnchor,
    Team,
    Track,
    User,
    Video,
)
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import track_edits as track_edits_service
from volleytrack.services.calibration import court_map

MAX_ANCHORS_PER_FRAME = 16


def _calibration(db: Session, video_id: str) -> Calibration | None:
    return db.scalar(select(Calibration).where(Calibration.video_id == video_id))


def _event_teams(db: Session, video: Video) -> tuple[str | None, str | None]:
    event = db.get(Event, video.event_id)
    if event is None:
        return None, None
    return event.team_a_id, event.team_b_id


def side_teams(
    db: Session, video: Video, frame_idx: int, switches: list[int] | None = None
) -> dict[str, str | None]:
    """Team on each side of the net at a frame.

    The calibration's near-side team and the other one, swapped after each side switch
    (``switches``, default: those of the video).
    DE: Team je Netzseite bei einem Frame: das Team der nahen Seite aus der Kalibrierung und
    das andere, nach jedem Seitenwechsel getauscht.
    """
    calibration = _calibration(db, video.id)
    team_a, team_b = _event_teams(db, video)
    near = calibration.near_side_team_id if calibration else None
    teams = [t for t in (team_a, team_b) if t]
    if near is None or near not in teams:
        return {"near": None, "far": None}
    others = [t for t in teams if t != near]
    far = others[0] if others else None
    marked = video.side_switches if switches is None else switches
    if swapped_at(frame_idx, marked or []):
        near, far = far, near
    return {"near": near, "far": far}


def set_side_switches(
    db: Session, user: User, storage: Storage, video_id: str, frames: list[int]
) -> Video | None:
    """Store the frames where the teams change halves and refresh a processed video.

    DE: Frames der Seitenwechsel speichern und ein verarbeitetes Video neu berechnen.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    new = sorted(set(frames))
    last = round((video.duration_s or 0.0) * (video.fps or 25.0))
    if new and last and new[-1] > last:
        raise ValueError("the side switch is after the end of the video")
    old = list(video.side_switches or [])
    if new == old:
        return video
    _move_anchors(db, video, old, new)
    video.side_switches = new or None
    if storage.exists(f"{video.storage_dir}/tracks_raw.parquet"):
        track_edits_service.enqueue_refresh(db, user, video_id=video_id)
    db.commit()
    db.refresh(video)
    return video


def _move_anchors(db: Session, video: Video, old: list[int], new: list[int]) -> None:
    """Give clicked players the team that stands on their side after the change.

    Only clicks that had the team of their side; another team was the owner's own choice.
    The lineup made from the clicks of a frame moves with them.
    DE: Angeklickten Spielern das Team geben, das nun auf ihrer Seite steht. Nur Klicks mit
    dem Team ihrer Seite; ein anderes hat der Besitzer selbst gewählt. Die aus den Klicks
    eines Frames erzeugte Aufstellung zieht mit um.
    """
    by_frame: dict[int, list[PlayerAnchor]] = defaultdict(list)
    for anchor in video_anchors(db, video):
        by_frame[anchor.frame_idx].append(anchor)
    for frame_idx, anchors in by_frame.items():
        before = side_teams(db, video, frame_idx, old)
        after = side_teams(db, video, frame_idx, new)
        if before == after or None in after.values():
            continue
        moved = [a for a in anchors if a.team_id == before[a.side]]
        if not moved:
            continue
        for anchor in moved:
            anchor.team_id = after[anchor.side]
        if len(moved) < len(anchors):
            continue
        swap = {before["near"]: after["near"], before["far"]: after["far"]}
        for lineup in db.scalars(
            select(Lineup).where(Lineup.video_id == video.id, Lineup.from_frame == frame_idx)
        ):
            lineup.team_id = swap.get(lineup.team_id, lineup.team_id)


def list_anchors(db: Session, user: User, video_id: str) -> list[dict] | None:
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    calibration = _calibration(db, video_id)
    homography = court_map(calibration, video) if calibration else None
    anchors = db.scalars(
        select(PlayerAnchor)
        .where(PlayerAnchor.video_id == video_id, PlayerAnchor.owner_id == user.id)
        .order_by(PlayerAnchor.frame_idx, PlayerAnchor.created_at)
    ).all()
    zones: dict[str, int] = {}
    if homography is not None:
        by_frame: dict[int, list[PlayerAnchor]] = defaultdict(list)
        for anchor in anchors:
            by_frame[anchor.frame_idx].append(anchor)
        for frame_anchors in by_frame.values():
            zones.update(anchor_zones(frame_anchors, homography))
    return [{**_out(anchor, homography), "zone": zones.get(anchor.id)} for anchor in anchors]


def _out(anchor: PlayerAnchor, homography: Court | None) -> dict:
    x_m = y_m = None
    if homography is not None:
        x_m, y_m = court_xy(homography, anchor.x_px, anchor.y_px)
    return {
        "id": anchor.id,
        "frame_idx": anchor.frame_idx,
        "x_px": anchor.x_px,
        "y_px": anchor.y_px,
        "x_m": x_m,
        "y_m": y_m,
        "side": anchor.side,
        "team_id": anchor.team_id,
        "number": anchor.number,
        "libero": anchor.libero,
        "zone": None,
    }


def save_anchors(
    db: Session,
    user: User,
    storage: Storage,
    *,
    video_id: str,
    frame_idx: int,
    anchors: list[dict],
) -> list[dict] | None:
    """Replace the anchors of one frame, derive lineups, and refresh a processed video.

    Each input anchor is ``{x_px, y_px, team_id?, number?, libero?}``. Needs a saved
    calibration (side and court position come from it). Returns the saved anchors with
    court position and lineup zone.
    DE: Anker eines Frames ersetzen, Aufstellungen ableiten und ein verarbeitetes Video
    neu berechnen. Braucht eine gespeicherte Kalibrierung.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    calibration = _calibration(db, video_id)
    if calibration is None:
        raise ValueError("calibrate the court first")
    if len(anchors) > MAX_ANCHORS_PER_FRAME:
        raise ValueError(f"at most {MAX_ANCHORS_PER_FRAME} players per frame")
    homography = court_map(calibration, video)
    by_side = side_teams(db, video, frame_idx)
    event_teams = {t for t in _event_teams(db, video) if t}

    resolved: list[PlayerAnchor] = []
    seen_numbers: set[tuple[str, int]] = set()
    for item in anchors:
        x_px, y_px = float(item["x_px"]), float(item["y_px"])
        _, y_m = court_xy(homography, x_px, y_px)
        side = side_of(y_m)
        team_id = item.get("team_id") or by_side[side]
        if team_id is not None and (
            teams_repo.get_team(db, user.id, team_id) is None
            or (event_teams and team_id not in event_teams)
        ):
            raise ValueError("team is not one of the event's teams")
        number = item.get("number")
        if number is not None:
            number = int(number)
            if not 1 <= number <= 99:
                raise ValueError("jersey numbers are 1-99")
            key = (team_id or side, number)
            if key in seen_numbers:
                raise ValueError(f"number {number} is clicked twice for one team")
            seen_numbers.add(key)
        resolved.append(
            PlayerAnchor(
                owner_id=user.id,
                video_id=video_id,
                frame_idx=frame_idx,
                x_px=x_px,
                y_px=y_px,
                side=side,
                team_id=team_id,
                number=number,
                libero=bool(item.get("libero")),
            )
        )

    db.execute(
        delete(PlayerAnchor).where(
            PlayerAnchor.video_id == video_id,
            PlayerAnchor.owner_id == user.id,
            PlayerAnchor.frame_idx == frame_idx,
        )
    )
    db.add_all(resolved)
    db.flush()
    _derive_lineups(db, user, video, frame_idx, resolved, homography)
    if storage.path_for(f"{video.storage_dir}/tracks_raw.parquet").exists():
        # Already processed: numbers, slots and the bridged gaps follow on the next
        # postprocess (a full re-processing also boosts weak detections at the clicks).
        # DE: Bereits verarbeitet: Nummern, Slots und Lücken folgen im nächsten
        # Postprocessing (eine neue Verarbeitung stärkt auch schwache Erkennungen).
        track_edits_service.enqueue_refresh(db, user, video_id=video_id)
    db.commit()
    zones = anchor_zones(resolved, homography)
    return [{**_out(a, homography), "zone": zones.get(a.id)} for a in resolved]


def delete_anchors(db: Session, user: User, storage: Storage, video_id: str, frame_idx: int):
    """Remove one frame's anchors (the derived lineups stay as manual lineups)."""
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    result = db.execute(
        delete(PlayerAnchor).where(
            PlayerAnchor.video_id == video_id,
            PlayerAnchor.owner_id == user.id,
            PlayerAnchor.frame_idx == frame_idx,
        )
    )
    if storage.path_for(f"{video.storage_dir}/tracks_raw.parquet").exists():
        track_edits_service.enqueue_refresh(db, user, video_id=video_id)
    db.commit()
    return result.rowcount


def anchor_zones(anchors: list[PlayerAnchor], homography: Court) -> dict[str, int]:
    """Anchor id → zone 1–6 for the non-libero anchors of each team/side.

    DE: Anker-ID → Zone 1–6 für die Nicht-Libero-Anker je Team/Seite.
    """
    groups: dict[str, dict[str, tuple[float, float]]] = defaultdict(dict)
    for anchor in anchors:
        if anchor.libero:
            continue
        groups[anchor.team_id or anchor.side][anchor.id] = court_xy(
            homography, anchor.x_px, anchor.y_px
        )
    zones: dict[str, int] = {}
    for positions in groups.values():
        zones.update(match_slots_to_zones(positions))
    return zones


def _derive_lineups(
    db: Session,
    user: User,
    video: Video,
    frame_idx: int,
    anchors: list[PlayerAnchor],
    homography: Court,
) -> None:
    """Write the starting lineup of each team from its numbered clicks (zones by position).

    The lineup row is the same one the zone grid edits, so the grid stays a manual
    override; saving the anchors again overwrites it.
    DE: Startaufstellung je Team aus den nummerierten Klicks schreiben (gleiche Zeile wie
    das Zonenraster, das so manuell überschreibbar bleibt).
    """
    by_team: dict[str, list[PlayerAnchor]] = defaultdict(list)
    for anchor in anchors:
        if anchor.team_id and anchor.number is not None:
            by_team[anchor.team_id].append(anchor)
    for team_id, team_anchors in by_team.items():
        court = [a for a in team_anchors if not a.libero]
        zones = lineup_zones(
            {a.id: court_xy(homography, a.x_px, a.y_px) for a in court},
            {a.id: int(a.number) for a in court if a.number is not None},
        )
        libero = next((a.number for a in team_anchors if a.libero), None)
        if not zones and libero is None:
            continue
        lineup = db.scalar(
            select(Lineup).where(
                Lineup.video_id == video.id,
                Lineup.team_id == team_id,
                Lineup.from_frame == frame_idx,
                Lineup.owner_id == user.id,
            )
        )
        if lineup is None:
            lineup = Lineup(
                owner_id=user.id, video_id=video.id, team_id=team_id, from_frame=frame_idx
            )
            db.add(lineup)
        lineup.zones = zones
        lineup.libero = libero


def video_anchors(db: Session, video: Video) -> list[PlayerAnchor]:
    """All anchors of a video (worker side; the video is already owner-checked).

    DE: Alle Anker eines Videos (Worker-Seite).
    """
    return list(
        db.scalars(
            select(PlayerAnchor)
            .where(PlayerAnchor.video_id == video.id, PlayerAnchor.owner_id == video.owner_id)
            .order_by(PlayerAnchor.frame_idx, PlayerAnchor.created_at)
        )
    )


def resolve_player_numbers(
    db: Session,
    video: Video,
    anchors: list[PlayerAnchor],
    matches: dict[str, int],
    identities: dict[int, str],
    read_numbers: dict[int, int] | None = None,
) -> int:
    """Set each track's player from the edit log, else from the clicked or read numbers.

    A manual ``assign`` edit (track editor, minimap, zone grid) always wins. Otherwise a
    track gets the number clicked for its slot on the anchor frame that covers its start:
    the first anchor frame covers everything before the second, and so on (a later set
    may have other players in a slot). Without a click, the number read off the jersey
    (``read_numbers``) counts. Tracks with none of them get no player, so an undone
    assignment or a removed click no longer shows. Returns the number of numbered tracks.
    DE: Spieler je Track aus dem Edit-Log, sonst aus den angeklickten Nummern setzen. Ein
    manuelles ``assign`` gewinnt immer; sonst gilt der Klick des Anker-Frames, der den
    Track-Beginn abdeckt, danach die vom Trikot gelesene Nummer. Sonst kein Spieler.
    """
    tracks = {t.track_no: t for t in db.scalars(select(Track).where(Track.video_id == video.id))}
    manual = replay(track_edits_service.non_undone_edits(db, video.id)).assigned

    frames = sorted({a.frame_idx for a in anchors})
    by_slot: dict[str, list[int]] = defaultdict(list)
    for no, slot in identities.items():
        by_slot[slot].append(no)
    clicked: dict[int, tuple[str, int]] = {}
    for anchor in anchors:
        track_no = matches.get(anchor.id)
        if track_no is None or anchor.team_id is None or anchor.number is None:
            continue
        i = frames.index(anchor.frame_idx)
        hi = frames[i + 1] if i + 1 < len(frames) else float("inf")
        own = tracks.get(track_no)
        lo = float("-inf") if i == 0 else min(anchor.frame_idx, own.frame_from if own else 0)
        slot = identities.get(track_no)
        members = by_slot.get(slot, [track_no]) if slot else [track_no]
        for no in members:
            track = tracks.get(no)
            if track is None:
                continue
            if no == track_no or lo <= track.frame_from < hi:
                clicked[no] = (anchor.team_id, int(anchor.number))

    read = _usable_readings(tracks, identities, {**clicked, **manual}, read_numbers or {})

    team_ids = {team for team, _ in [*manual.values(), *clicked.values(), *read.values()]}
    existing_teams = (
        set(
            db.scalars(
                select(Team.id).where(Team.id.in_(team_ids), Team.owner_id == video.owner_id)
            )
        )
        if team_ids
        else set()
    )
    players: dict[tuple[str, int], Player] = {}

    def player_for(team_id: str, number: int) -> Player | None:
        if team_id not in existing_teams:
            return None
        key = (team_id, number)
        if key not in players:
            player = db.scalar(
                select(Player).where(
                    Player.team_id == team_id,
                    Player.number == number,
                    Player.owner_id == video.owner_id,
                )
            )
            if player is None:
                player = Player(owner_id=video.owner_id, team_id=team_id, number=number)
                db.add(player)
                db.flush()
            players[key] = player
        return players[key]

    numbered = 0
    for no, track in tracks.items():
        source = manual.get(no) or clicked.get(no) or read.get(no)
        player = player_for(*source) if source else None
        if player is None:
            track.player_id = None
            continue
        track.player_id = player.id
        track.team_id = player.team_id
        track.team_confidence = 1.0
        numbered += 1
    return numbered


def _usable_readings(
    tracks: dict[int, Track],
    identities: dict[int, str],
    given: dict[int, tuple[str, int]],
    read_numbers: dict[int, int],
) -> dict[int, tuple[str, int]]:
    """Read numbers that do not contradict what the owner gave (``given``).

    A slot the owner numbered keeps only that number, and a number the owner gave to one
    slot is not read into another one.
    DE: Gelesene Nummern, die den Angaben des Besitzers nicht widersprechen: ein von ihm
    nummerierter Slot behält nur diese Nummer, und sie erscheint in keinem anderen Slot.
    """
    numbered: dict[str, set[int]] = defaultdict(set)
    owners: dict[tuple[str, int], set[str | None]] = defaultdict(set)
    for no, (team_id, number) in given.items():
        slot = identities.get(no)
        if slot:
            numbered[slot].add(number)
        owners[(team_id, number)].add(slot)
    usable: dict[int, tuple[str, int]] = {}
    for no, number in read_numbers.items():
        slot, track = identities.get(no), tracks.get(no)
        if track is None or track.team_id is None or slot is None:
            continue
        key = (track.team_id, number)
        if numbered.get(slot, {number}) == {number} and owners.get(key, {slot}) == {slot}:
            usable[no] = key
    return usable
