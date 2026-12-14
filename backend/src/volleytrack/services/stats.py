"""Event/player/comparison statistics read from the derived stats.json.

DE: Event-/Spieler-/Vergleichs-Statistiken aus dem abgeleiteten stats.json.
"""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import User
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import videos as videos_repo


def event_stats(db: Session, user: User, storage: Storage, event_id: str) -> dict | None:
    """Aggregate per-player stats over the event's videos (time-weighted is simplified)."""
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
        for track_id, player_stats in data.get("players", {}).items():
            if track_id not in players:
                players[track_id] = dict(player_stats)
                players[track_id]["videos"] = 1
            else:
                players[track_id]["distance_m"] += player_stats.get("distance_m", 0.0)
                players[track_id]["sprints"] += player_stats.get("sprints", 0)
                players[track_id]["videos"] += 1
        rallies.extend(data.get("rallies", []))

    return {
        "event_id": event_id,
        "videos": len(videos),
        "players": players,
        "rallies": rallies,
    }


def player_stats(
    db: Session, user: User, storage: Storage, player_id: str, event_ids: list[str] | None
) -> dict:
    """Per-player stats across events. Player→track assignment is wired in M7."""
    return {"player_id": player_id, "event_ids": event_ids or [], "events": []}


def compare(
    db: Session, user: User, storage: Storage, team_id: str | None, event_ids: list[str] | None
) -> dict:
    """Cross-event comparison (SPEC §5.10): per-track stats across the selected events."""
    selected = event_ids or []
    events: list[dict] = []
    per_track: dict[str, dict[str, dict]] = {}

    for event_id in selected:
        event = events_repo.get_event(db, user.id, event_id)
        if event is None:
            continue
        events.append({"id": event.id, "title": event.title})
        for video in videos_repo.list_videos(db, user.id, event_id):
            stats_path = storage.path_for(f"{video.storage_dir}/stats.json")
            if not stats_path.exists():
                continue
            data = json.loads(stats_path.read_text())
            for track_id, stats in data.get("players", {}).items():
                per_track.setdefault(track_id, {})[event_id] = stats

    players: list[dict] = []
    for track_id, by_event in per_track.items():
        distances = [s.get("distance_per_min", 0.0) for s in by_event.values()]
        speeds = [s.get("max_speed_mps", 0.0) for s in by_event.values()]
        zones: dict[str, list[float]] = {}
        for stats in by_event.values():
            for zone, value in stats.get("zones_pct", {}).items():
                zones.setdefault(str(zone), []).append(value)

        players.append(
            {
                "track_id": track_id,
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
