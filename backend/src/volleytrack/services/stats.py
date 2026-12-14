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
    """Cross-event comparison (M8). Returns an empty shell for now."""
    return {"team_id": team_id, "event_ids": event_ids or [], "players": []}
