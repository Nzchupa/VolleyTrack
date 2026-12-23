"""Event/player/comparison statistics read from the derived stats.json.

Stats are keyed by player (team + jersey number) where a track is assigned and by
per-video track otherwise; unassigned tracks are never summed across videos.
DE: Event-/Spieler-/Vergleichs-Statistiken aus dem abgeleiteten stats.json.
"""

from __future__ import annotations

import json

import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.stats import occupancy, smooth_heatmap
from volleytrack.db.models import Player, User
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import score as score_service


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
        "distance_m": distance_m,
        "distance_per_min": distance_m / (visible_s / 60.0) if visible_s > 0 else 0.0,
        "avg_speed_mps": distance_m / visible_s if visible_s > 0 else 0.0,
        "max_speed_mps": max(p.get("max_speed_mps", 0.0) for p in parts),
        "sprints": sum(p.get("sprints", 0) for p in parts),
        "zones_pct": zones,
        "videos": sum(p.get("videos", 1) for p in parts),
        "sources": [source for p in parts for source in p.get("sources", [])],
    }


def _event_players(db: Session, user: User, storage: Storage, event_id: str) -> dict[str, dict]:
    """Players of an event over all its videos; unassigned tracks stay per video.

    DE: Spieler eines Events über alle Videos; nicht zugeordnete Tracks je Video.
    """
    parts: dict[str, list[dict]] = {}
    for video in videos_repo.list_videos(db, user.id, event_id):
        for key, player in _load_players(storage, video).items():
            if player.get("number") is None:
                key = f"{video.id}:{key}"
            track_ids = player.get("track_ids") or [player.get("track_id")]
            source = {"video_id": video.id, "track_ids": [t for t in track_ids if t]}
            parts.setdefault(key, []).append({**player, "key": key, "sources": [source]})
    return {key: combine(items) for key, items in parts.items()}


def event_stats(db: Session, user: User, storage: Storage, event_id: str) -> dict | None:
    """Aggregate stats over the event's videos; assigned players are summed."""
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    videos = videos_repo.list_videos(db, user.id, event_id)
    players = _event_players(db, user, storage, event_id)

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
        },
    }


def player_heatmap(
    db: Session, user: User, storage: Storage, event_id: str, key: str
) -> list[list[float]] | None:
    """Heatmap of one player of an event: all their tracks in all videos.

    DE: Heatmap eines Spielers eines Events: alle seine Tracks in allen Videos.
    """
    if events_repo.get_event(db, user.id, event_id) is None:
        return None
    player = _event_players(db, user, storage, event_id).get(key)
    if player is None:
        return None
    total = None
    for source in player["sources"]:
        video = videos_repo.get_video(db, user.id, source["video_id"])
        path = storage.path_for(f"{video.storage_dir}/positions.parquet") if video else None
        if path is None or not path.exists():
            continue
        rows = pq.read_table(
            path,
            filters=[("track_id", "in", source["track_ids"])],
        ).to_pylist()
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
