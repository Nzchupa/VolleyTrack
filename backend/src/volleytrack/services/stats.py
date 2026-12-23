"""Event/player/comparison statistics read from the derived stats.json.

Stats are keyed by player (team + jersey number) where a track is assigned and by
per-video track otherwise; unassigned tracks are never summed across videos.
DE: Event-/Spieler-/Vergleichs-Statistiken aus dem abgeleiteten stats.json.
"""

from __future__ import annotations

import json

import pyarrow.parquet as pq
from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.rows import Rows
from volleytrack.cv.sides import swapped, turn
from volleytrack.cv.stats import occupancy, smooth_heatmap
from volleytrack.cv.stats import player_stats as stats_of
from volleytrack.db.models import Calibration, Event, Player, User, Video
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import score as score_service

# First and last frame looked at, per video id. None = everything.
# DE: Erster und letzter betrachteter Frame je Video-ID. None = alles.
Windows = dict[str, tuple[int, int]]


class UnknownScopeError(LookupError):
    """The event has no such set or rally (DE: diesen Satz oder Ballwechsel gibt es nicht)."""


def _windows(
    db: Session, user: User, event_id: str, set_no: int | None, rally_id: str | None
) -> Windows | None:
    """The part of each video that belongs to a set or a rally.

    A set runs from the start of its first rally to the end of its last one, pauses
    included, like the numbers of the whole match. Read from the rallies as they are now,
    so moved borders count at once.
    DE: Ein Satz reicht vom Beginn seines ersten bis zum Ende seines letzten Ballwechsels,
    mit Pausen, wie die Zahlen des ganzen Spiels. Verschobene Grenzen gelten sofort.
    """
    if set_no is None and rally_id is None:
        return None
    rallies = (score_service.event_score(db, user, event_id) or {}).get("rallies", [])
    windows: Windows = {}
    for rally in rallies:
        if rally["id"] != rally_id if rally_id is not None else rally["set_no"] != set_no:
            continue
        first, last = windows.get(rally["video_id"], (rally["frame_start"], rally["frame_end"]))
        windows[rally["video_id"]] = (
            min(first, rally["frame_start"]),
            max(last, rally["frame_end"]),
        )
    if not windows:
        raise UnknownScopeError("no such set or rally")
    return windows


def _track_ids(player: dict) -> list[str]:
    return [t for t in player.get("track_ids") or [player.get("track_id")] if t]


def _players_within(storage: Storage, video: Video, window: tuple[int, int]) -> dict[str, dict]:
    """The players of ``stats.json`` with their numbers for one stretch of the video.

    DE: Die Spieler aus ``stats.json`` mit ihren Werten für einen Abschnitt des Videos.
    """
    path = storage.path_for(f"{video.storage_dir}/positions.parquet")
    if not path.exists():
        return {}
    table = pq.read_table(
        path, filters=[("frame_idx", ">=", window[0]), ("frame_idx", "<=", window[1])]
    )
    rows = Rows.from_table(table)
    tracks = rows.groups("track_id")
    out: dict[str, dict] = {}
    for key, player in _load_players(storage, video).items():
        parts = [tracks[t] for t in _track_ids(player) if t in tracks]
        stats = stats_of(Rows.concat(parts, rows.names), fps=video.fps or 25.0) if parts else None
        if stats and stats["visible_s"] > 0:
            out[key] = {**player, **stats}
    return out


def _load_players(storage: Storage, video) -> dict[str, dict]:
    stats_path = storage.path_for(f"{video.storage_dir}/stats.json")
    if not stats_path.exists():
        return {}
    return json.loads(stats_path.read_text()).get("players", {})


def combine(parts: list[dict]) -> dict:
    """Stats of one player over several stretches of play (videos or events).

    Amounts add up, rates follow the summed amounts, and zone shares are weighted by the
    time behind them, so ten minutes count more than one.
    DE: Statistik eines Spielers über mehrere Abschnitte. Mengen werden addiert, Raten
    folgen den Summen, Zonenanteile sind nach Zeit gewichtet.
    """
    first = parts[0]
    visible_s = sum(p.get("visible_s", 0.0) for p in parts)
    distance_m = sum(p.get("distance_m", 0.0) for p in parts)
    zones: dict[str, float] = {}
    for part in parts:
        share = part.get("visible_s", 0.0) / visible_s if visible_s > 0 else 1.0 / len(parts)
        for zone, value in part.get("zones_pct", {}).items():
            zones[str(zone)] = zones.get(str(zone), 0.0) + share * value
    return {
        **{k: first.get(k) for k in ("key", "label", "team_id", "number", "identity")},
        "visible_s": visible_s,
        # None: computed before the share of estimated time was kept.
        # DE: None: berechnet, bevor der geschätzte Anteil gespeichert wurde.
        "estimated_s": sum(p["estimated_s"] for p in parts)
        if all(p.get("estimated_s") is not None for p in parts)
        else None,
        "distance_m": distance_m,
        "distance_per_min": distance_m / (visible_s / 60.0) if visible_s > 0 else 0.0,
        "avg_speed_mps": distance_m / visible_s if visible_s > 0 else 0.0,
        "max_speed_mps": max(p.get("max_speed_mps", 0.0) for p in parts),
        "sprints": sum(p.get("sprints", 0) for p in parts),
        "zones_pct": zones,
        "videos": sum(p.get("videos", 1) for p in parts),
        "sources": [source for p in parts for source in p.get("sources", [])],
    }


def _event_players(
    db: Session, user: User, storage: Storage, event_id: str, windows: Windows | None = None
) -> dict[str, dict]:
    """Players of an event over all its videos; unassigned tracks stay per video.

    With ``windows`` only for these stretches of the videos.
    DE: Spieler eines Events über alle Videos; nicht zugeordnete Tracks je Video. Mit
    ``windows`` nur für diese Abschnitte.
    """
    parts: dict[str, list[dict]] = {}
    for video in videos_repo.list_videos(db, user.id, event_id):
        if windows is None:
            players = _load_players(storage, video)
        elif video.id in windows:
            players = _players_within(storage, video, windows[video.id])
        else:
            continue
        for key, player in players.items():
            if player.get("number") is None:
                key = f"{video.id}:{key}"
            source = {"video_id": video.id, "track_ids": _track_ids(player)}
            parts.setdefault(key, []).append({**player, "key": key, "sources": [source]})
    return {key: combine(items) for key, items in parts.items()}


def event_stats(
    db: Session,
    user: User,
    storage: Storage,
    event_id: str,
    *,
    set_no: int | None = None,
    rally_id: str | None = None,
) -> dict | None:
    """Aggregate stats over the event's videos; assigned players are summed.

    ``set_no`` or ``rally_id`` limit the players' numbers to one set or rally.
    DE: ``set_no`` oder ``rally_id`` begrenzen die Spielerwerte auf Satz oder Ballwechsel.
    """
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    videos = videos_repo.list_videos(db, user.id, event_id)
    windows = _windows(db, user, event_id, set_no, rally_id)
    players = _event_players(db, user, storage, event_id, windows)

    # Rallies come from the table, not stats.json, so manual edits show up without a
    # re-run of the stats job; they carry the derived score (SPEC §5.8a).
    # DE: Ballwechsel aus der Tabelle statt aus stats.json, mit abgeleitetem Spielstand.
    score = score_service.event_score(db, user, event_id, storage) or {}
    rallies = score.get("rallies", [])

    return {
        "event_id": event_id,
        "videos": len(videos),
        "players": players,
        "rallies": rallies,
        "score": {
            "team_a_id": score.get("team_a_id"),
            "team_b_id": score.get("team_b_id"),
            "sets": score.get("sets", []),
            "sets_won": score.get("sets_won", [0, 0]),
            "rotations": score.get("rotations", []),
        },
    }


def _starts_turned(db: Session, event: Event, videos: list[Video]) -> dict[str, bool]:
    """Per video: do the teams start on other halves than at the start of the event?

    Known from the near-side team of the calibrations; without one a video counts as not
    turned.
    DE: Je Video: Beginnen die Teams auf anderen Hälften als zu Beginn des Events? Aus dem
    nahen Team der Kalibrierungen; ohne Angabe gilt das Video als nicht gedreht.
    """
    near = dict(
        db.execute(
            select(Calibration.video_id, Calibration.near_side_team_id).where(
                Calibration.video_id.in_([v.id for v in videos])
            )
        ).all()
    )
    teams = [near.get(v.id) for v in videos]
    known = [t for t in teams if t is not None and t in (event.team_a_id, event.team_b_id)]
    return {v.id: t in known and t != known[0] for v, t in zip(videos, teams, strict=True)}


def player_heatmap(
    db: Session,
    user: User,
    storage: Storage,
    event_id: str,
    key: str,
    *,
    set_no: int | None = None,
    rally_id: str | None = None,
) -> list[list[float]] | None:
    """Heatmap of one player of an event: all their tracks in all videos.

    Drawn as if the teams never changed halves, or one player would show up on both.
    DE: Heatmap eines Spielers eines Events: alle seine Tracks in allen Videos. Gezeichnet,
    als hätten die Teams nie die Seiten gewechselt, sonst stünde er auf beiden Hälften.
    """
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    windows = _windows(db, user, event_id, set_no, rally_id)
    # Which tracks are the player's does not depend on the stretch looked at.
    # DE: Welche Tracks dem Spieler gehören, hängt nicht vom Abschnitt ab.
    player = _event_players(db, user, storage, event_id).get(key)
    turned = _starts_turned(db, event, videos_repo.list_videos(db, user.id, event_id))
    if player is None:
        return None
    total = None
    for source in player["sources"]:
        video = videos_repo.get_video(db, user.id, source["video_id"])
        path = storage.path_for(f"{video.storage_dir}/positions.parquet") if video else None
        if path is None or not path.exists():
            continue
        filters = [("track_id", "in", source["track_ids"])]
        if windows is not None:
            if video.id not in windows:
                continue
            first, last = windows[video.id]
            filters += [("frame_idx", ">=", first), ("frame_idx", "<=", last)]
        rows = Rows.from_table(pq.read_table(path, filters=filters))
        where = swapped(rows.column("frame_idx"), video.side_switches or []) ^ turned[video.id]
        x_m, y_m = turn(rows.column("x_m"), rows.column("y_m"), where)
        rows = rows.with_columns(x_m=x_m, y_m=y_m)
        # Seconds, not samples: videos may differ in frame rate.
        # DE: Sekunden statt Samples: Videos können verschiedene Bildraten haben.
        seconds = occupancy(rows) / (video.fps or 25.0)
        total = seconds if total is None else total + seconds
    return smooth_heatmap(total).tolist() if total is not None else None


def player_stats(
    db: Session, user: User, storage: Storage, player_id: str, event_ids: list[str] | None
) -> dict:
    """Per-player stats across events, keyed by the player's (team, number)."""
    player = db.get(Player, player_id)
    if player is None or player.owner_id != user.id:
        return {"player_id": player_id, "number": None, "events": []}

    key = f"player:{player.team_id}:{player.number}"
    events: list[dict] = []
    for event_id in event_ids or []:
        event = events_repo.get_event(db, user.id, event_id)
        if event is None:
            continue
        entry = _event_players(db, user, storage, event_id).get(key)
        if entry:
            events.append({"event_id": event_id, "stats": entry})
    return {"player_id": player_id, "number": player.number, "events": events}


def compare(
    db: Session, user: User, storage: Storage, team_id: str | None, event_ids: list[str] | None
) -> dict:
    """Cross-event comparison of assigned players only (SPEC §5.10)."""
    selected = event_ids or []
    events: list[dict] = []
    per_player: dict[str, dict[str, dict]] = {}

    for event_id in selected:
        event = events_repo.get_event(db, user.id, event_id)
        if event is None:
            continue
        events.append({"id": event.id, "title": event.title})
        for key, stats in _event_players(db, user, storage, event_id).items():
            if stats.get("number") is None:
                continue  # unassigned tracks are not compared across videos
            if team_id and stats.get("team_id") != team_id:
                continue
            per_player.setdefault(key, {})[event_id] = stats

    players: list[dict] = []
    for key, by_event in per_player.items():
        total = combine(list(by_event.values()))
        players.append(
            {
                "key": key,
                "label": total["label"] or key,
                "number": total["number"],
                "team_id": total["team_id"],
                "avg_distance_per_min": total["distance_per_min"],
                "max_speed_mps": total["max_speed_mps"],
                "sprints": total["sprints"],
                "zones_pct": total["zones_pct"],
                "per_event": {
                    event_id: {"distance_per_min": s.get("distance_per_min", 0.0)}
                    for event_id, s in by_event.items()
                },
            }
        )

    return {"events": events, "players": players}
