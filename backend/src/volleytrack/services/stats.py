"""Event/player/comparison statistics read from the derived stats.json.

Stats are keyed by player (team + jersey number) where a track is assigned and by
per-video track otherwise; unassigned tracks are never summed across videos.
DE: Event-/Spieler-/Vergleichs-Statistiken aus dem abgeleiteten stats.json.
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Player, Rally, User
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import videos as videos_repo


def _load_players(storage: Storage, video) -> dict[str, dict]:
    stats_path = storage.path_for(f"{video.storage_dir}/stats.json")
    if not stats_path.exists():
        return {}
    return json.loads(stats_path.read_text()).get("players", {})


def event_stats(db: Session, user: User, storage: Storage, event_id: str) -> dict | None:
    """Aggregate stats over the event's videos; assigned players are summed."""
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    videos = videos_repo.list_videos(db, user.id, event_id)

    players: dict[str, dict] = {}
    rallies: list[dict] = []
    for video in videos:
        stats_path = storage.path_for(f"{video.storage_dir}/stats.json")
        if not stats_path.exists():
            continue
        data = json.loads(stats_path.read_text())
        for key, player_stats in data.get("players", {}).items():
            if player_stats.get("number") is not None:
                if key not in players:
                    players[key] = dict(player_stats)
                    players[key]["videos"] = 1
                    players[key]["video_id"] = video.id
                else:
                    total = players[key]
                    total["distance_m"] += player_stats.get("distance_m", 0.0)
                    total["sprints"] += player_stats.get("sprints", 0)
                    total["visible_s"] = total.get("visible_s", 0.0) + player_stats.get(
                        "visible_s", 0.0
                    )
                    total["max_speed_mps"] = max(
                        total.get("max_speed_mps", 0.0), player_stats.get("max_speed_mps", 0.0)
                    )
                    # Rates follow the summed totals.
                    # DE: Raten aus den summierten Werten.
                    if total["visible_s"] > 0:
                        total["avg_speed_mps"] = total["distance_m"] / total["visible_s"]
                        total["distance_per_min"] = total["distance_m"] / (
                            total["visible_s"] / 60.0
                        )
                    players[key]["videos"] += 1
            else:
                # Unassigned tracks stay per-video and are not summed.
                players[f"{video.id}:{key}"] = {
                    **player_stats,
                    "key": f"{video.id}:{key}",
                    "video_id": video.id,
                }

    # Rallies come from the table, not stats.json, so manual edits show up without a
    # re-run of the stats job.
    # DE: Ballwechsel aus der Tabelle statt aus stats.json, damit manuelle Änderungen
    # ohne neuen Stats-Lauf sichtbar sind.
    if videos:
        by_id = {video.id: video for video in videos}
        for rally in db.scalars(
            select(Rally)
            .where(Rally.video_id.in_(by_id), Rally.deleted.is_(False))
            .order_by(Rally.video_id, Rally.frame_start)
        ):
            video = by_id[rally.video_id]
            rallies.append(
                {
                    "video_id": video.id,
                    "video": video.original_filename,
                    "fps": video.fps or 25.0,
                    "frame_start": rally.frame_start,
                    "frame_end": rally.frame_end,
                    "source": rally.source,
                    "serving_team_id": rally.serving_team_id,
                }
            )

    return {
        "event_id": event_id,
        "videos": len(videos),
        "players": players,
        "rallies": rallies,
    }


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
        for video in videos_repo.list_videos(db, user.id, event_id):
            entry = _load_players(storage, video).get(key)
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
        for video in videos_repo.list_videos(db, user.id, event_id):
            for key, stats in _load_players(storage, video).items():
                if stats.get("number") is None:
                    continue  # unassigned tracks are not compared across videos
                per_player.setdefault(key, {})[event_id] = stats

    players: list[dict] = []
    for key, by_event in per_player.items():
        distances = [s.get("distance_per_min", 0.0) for s in by_event.values()]
        speeds = [s.get("max_speed_mps", 0.0) for s in by_event.values()]
        zones: dict[str, list[float]] = {}
        for stats in by_event.values():
            for zone, value in stats.get("zones_pct", {}).items():
                zones.setdefault(str(zone), []).append(value)

        first = next(iter(by_event.values()))
        players.append(
            {
                "key": key,
                "label": first.get("label", key),
                "number": first.get("number"),
                "avg_distance_per_min": sum(distances) / len(distances) if distances else 0.0,
                "max_speed_mps": max(speeds) if speeds else 0.0,
                "sprints": sum(s.get("sprints", 0) for s in by_event.values()),
                "zones_pct": {zone: sum(values) / len(values) for zone, values in zones.items()},
                "per_event": {
                    event_id: {"distance_per_min": s.get("distance_per_min", 0.0)}
                    for event_id, s in by_event.items()
                },
            }
        )

    return {"events": events, "players": players}
