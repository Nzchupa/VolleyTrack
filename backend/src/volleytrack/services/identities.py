"""Player identities ("slots" such as A3) and display labels for tracks (SPEC §5.6a).

The automatic stitching result is a derived file (``identities.json``, rewritten by each
postprocess run); manual ``identity`` edits from the track edit log are applied on read.
Labels shown in the UI: jersey number if assigned, else the slot, else the raw track number.
DE: Spieler-Identitäten („Slots“ wie A3) und Anzeige-Labels für Tracks. Die automatische
Zuordnung ist eine abgeleitete Datei; manuelle ``identity``-Edits werden beim Lesen
angewendet. Label: Rückennummer, sonst Slot, sonst Roh-Tracknummer.
"""

from __future__ import annotations

import json
from collections import defaultdict

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage, write_text_atomic
from volleytrack.cv.appearance import TrackLook
from volleytrack.cv.edits import replay
from volleytrack.cv.geometry import NET_Y_M, Court
from volleytrack.cv.identity import (
    TEAM_CAPACITY,
    make_tracklets,
    stitch_identities,
)
from volleytrack.cv.postprocess import foot_points
from volleytrack.cv.rallies import base_track_no
from volleytrack.cv.recognise import people_of, sides_by_look, slots_by_look
from volleytrack.cv.rows import Rows
from volleytrack.cv.sides import swapped, turn
from volleytrack.db.models import Player, Team, Track, Video
from volleytrack.services import track_edits as track_edits_service

IDENTITIES_FILE = "identities.json"


def _path(storage: Storage, video: Video):
    return storage.path_for(f"{video.storage_dir}/{IDENTITIES_FILE}")


SIDE_NEAR = "side:near"
SIDE_FAR = "side:far"


def team_prefixes(db: Session, team_ids: set[str]) -> dict[str, str]:
    """Letters per team: "my team" first, then by name (A, B, C, …).

    DE: Buchstaben je Team: „meine Mannschaft“ zuerst, dann nach Name.
    """
    teams = db.scalars(select(Team).where(Team.id.in_(team_ids))).all() if team_ids else []
    ordered = sorted(teams, key=lambda team: (not team.is_mine, team.name.lower(), team.id))
    return {team.id: chr(ord("A") + i) for i, team in enumerate(ordered)}


def compute_identities(
    db: Session,
    video: Video,
    storage: Storage,
    rows: Rows,
    homography: Court,
    *,
    pins: dict[int, str] | None = None,
    pin_sides: dict[int, str] | None = None,
    side_switches: list[int] | None = None,
    looks: dict[int, TrackLook] | None = None,
) -> tuple[dict[int, str], dict[int, int]]:
    """Stitch the kept, visible tracks of ``video`` into slots and write ``identities.json``.

    ``rows`` are track rows with the edits applied, after filtering (play area, min
    duration). Hidden tracks (referees, deleted) are left out. ``pins`` maps tracks matched to a
    clicked player to that click ("frame:key"); ``pin_sides`` gives their side of the net
    ("near"/"far"), used when the event has no teams. After an odd number of
    ``side_switches`` the halves count the other way round. With ``looks`` the tracks are
    joined by looks and jersey number, else by time and place only. Returns the slot and,
    where it could be read, the jersey number per track.
    DE: Gefilterte, sichtbare Tracks zu Slots verbinden und ``identities.json`` schreiben.
    ``pins``: Tracks, die einem angeklickten Spieler zugeordnet sind. Mit ``looks`` nach
    Aussehen und Rückennummer, sonst nur nach Zeit und Ort. Liefert Slot und, wo lesbar,
    Nummer je Track.
    """
    tracks = {t.track_no: t for t in db.scalars(select(Track).where(Track.video_id == video.id))}
    by_track = {
        no: track_rows.sorted_by("frame_idx")
        for no, track_rows in Rows.of(rows).groups("track_no").items()
        if no in tracks and not tracks[no].hidden
    }

    # In the team frame a player stands in the same place before and after a side switch, so
    # the slots of the two sets find each other.
    # DE: Im Team-Rahmen steht ein Spieler vor und nach dem Seitenwechsel am selben Platz, so
    # finden die Slots beider Sätze zueinander.
    xy = {
        no: turn(
            *foot_points(track_rows, homography),
            swapped(track_rows.column("frame_idx"), side_switches or []),
        )
        for no, track_rows in by_track.items()
    }
    groups: dict[int, str | None] = {no: tracks[no].team_id for no in by_track}
    team_ids = {g for g in groups.values() if g}
    teams = {t.id: t for t in db.scalars(select(Team).where(Team.id.in_(team_ids)))}
    # 6 on court, +1 when the team has a separate libero colour.
    # DE: 6 auf dem Feld, +1 wenn das Team eine eigene Libero-Farbe hat.
    capacity = {
        team_id: (TEAM_CAPACITY if team.color_libero else TEAM_CAPACITY - 1)
        for team_id, team in teams.items()
    }
    group_labels = team_prefixes(db, team_ids)
    if not team_ids:
        # No teams known (event without teams): split by side of the net, so there are
        # two groups of 6 (A near, B far) instead of one long "?" or A1–A14 list.
        # DE: Keine Teams bekannt: nach Netzseite trennen, zwei Gruppen à 6 (A nah, B fern).
        near = {no: float(np.median(xy[no][1])) < NET_Y_M for no in by_track}
        if looks:
            people = people_of(make_tracklets(by_track, xy, groups), looks)
            near = sides_by_look(people, near, {no: xy[no][1] for no in by_track})
        near |= {no: side == "near" for no, side in (pin_sides or {}).items() if no in near}
        groups = {no: SIDE_NEAR if near[no] else SIDE_FAR for no in by_track}
        group_labels = {SIDE_NEAR: "A", SIDE_FAR: "B"}
        capacity = {SIDE_NEAR: TEAM_CAPACITY - 1, SIDE_FAR: TEAM_CAPACITY - 1}
    # Room for every player clicked on one frame (e.g. a libero without its own colour).
    # DE: Platz für alle auf einem Frame angeklickten Spieler (z. B. Libero ohne eigene Farbe).
    per_frame: dict[tuple[str, str], int] = defaultdict(int)
    for no, pin in (pins or {}).items():
        if no in groups and groups[no]:
            per_frame[(str(groups[no]), pin.split(":", 1)[0])] += 1
    for (group, _frame), count in per_frame.items():
        capacity[group] = max(capacity.get(group, TEAM_CAPACITY), count)
    tracklets = make_tracklets(by_track, xy, groups)
    numbers: dict[int, int] = {}
    if looks:
        identities, numbers = slots_by_look(
            tracklets, looks, group_labels=group_labels, capacity=capacity, pins=pins
        )
    else:
        identities = stitch_identities(
            tracklets, group_labels=group_labels, capacity=capacity, pins=pins
        )
    write_text_atomic(
        _path(storage, video),
        json.dumps({str(no): label for no, label in sorted(identities.items())}, indent=1),
    )
    return identities, numbers


def load_identities(db: Session, storage: Storage, video: Video) -> dict[int, str]:
    """Automatic slots with manual ``identity`` edits applied (empty if not computed yet)."""
    path = _path(storage, video)
    auto = (
        {int(no): label for no, label in json.loads(path.read_text()).items()}
        if path.exists()
        else {}
    )
    return {**auto, **replay(track_edits_service.non_undone_edits(db, video.id)).slots}


def track_info(db: Session, storage: Storage, video: Video) -> dict[int, dict]:
    """Raw track number → ``{label, identity, number, team_id, player}`` for the UI.

    ``label`` is the jersey number if assigned, else the slot (e.g. "A3"), else "#<no>".
    ``player`` is False for people the pipeline judged off the court: hidden tracks, and
    tracks that got neither a slot nor a number (filtered out, bench, stands). Videos
    processed before slots existed count every visible track as a player.
    DE: Roh-Tracknummer → Anzeige-Infos; Label = Nummer, sonst Slot, sonst "#<Nr>".
    ``player`` = False für Personen außerhalb des Feldes (versteckt, ohne Slot und Nummer).
    """
    identities = load_identities(db, storage, video)
    has_slots = _path(storage, video).exists()
    tracks = db.scalars(select(Track).where(Track.video_id == video.id)).all()
    player_ids = {t.player_id for t in tracks if t.player_id}
    players = (
        {p.id: p for p in db.scalars(select(Player).where(Player.id.in_(player_ids)))}
        if player_ids
        else {}
    )
    info: dict[int, dict] = {}
    for track in tracks:
        player = players.get(track.player_id) if track.player_id else None
        identity = identities.get(track.track_no)
        number = player.number if player else None
        info[track.track_no] = {
            "label": str(number) if number is not None else identity or f"#{track.track_no}",
            "identity": identity,
            "number": number,
            "team_id": player.team_id if player else track.team_id,
            "player": not track.hidden
            and (not has_slots or identity is not None or number is not None),
        }
    return info


def resolve_track_no(track_id: str, edits: list[dict]) -> int | None:
    """Raw track number behind a positions ``track_id`` ("12", "12a", or "m3" from a merge).

    Today ``track_id`` is the track number after the edits. Positions files written before
    2026-12-23 hold "12a" (split) and "m3" (merge): merges and splits shared one counter,
    so "m3" is the third such edit; its first track stands for the merged track.
    DE: Roh-Tracknummer hinter einer ``track_id`` ("12", "12a" oder "m3" aus einem Merge).
    """
    no = base_track_no(track_id)
    if no is not None:
        return no
    counter = 0
    for edit in edits:
        if edit.get("op") in ("merge", "split"):
            counter += 1
            if edit["op"] == "merge" and f"m{counter}" == track_id and edit.get("track_nos"):
                return int(edit["track_nos"][0])
    return None


def assign_slot(
    db: Session,
    user,
    *,
    video_id: str,
    identity: str,
    team_id: str,
    number: int,
    from_frame: int | None = None,
    to_frame: int | None = None,
    storage: Storage,
    batch: str | None = None,
    refresh: bool = True,
) -> list[int] | None:
    """Assign (team, number) to every track of a slot, optionally from ``from_frame`` on.

    ``from_frame`` models a substitution: tracks of the slot that start at or after it get
    the new number, earlier ones keep theirs; ``to_frame`` (exclusive) limits it to tracks
    starting before the next set. Returns the assigned track numbers. ``batch`` groups several
    slots into one undo step (see ``track_edits.assign_tracks``).
    DE: (Team, Nummer) allen Tracks eines Slots zuordnen, optional ab ``from_frame``
    (Auswechslung). Liefert die zugeordneten Tracknummern.
    """
    from volleytrack.db.repositories import videos as videos_repo

    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    identities = load_identities(db, storage, video)
    starts = {
        t.track_no: t.frame_from
        for t in db.scalars(select(Track).where(Track.video_id == video_id))
    }
    track_nos = sorted(no for no, label in identities.items() if label == identity and no in starts)
    if from_frame is not None or to_frame is not None:
        lo = from_frame if from_frame is not None else -1
        hi = to_frame if to_frame is not None else float("inf")
        track_nos = [no for no in track_nos if lo <= starts[no] < hi]
    if not track_nos:
        return []
    return track_edits_service.assign_tracks(
        db,
        user,
        storage,
        video_id=video_id,
        track_nos=track_nos,
        team_id=team_id,
        number=number,
        batch=batch,
        refresh=refresh,
    )
