"""Jump heights and serve speeds per player, both estimates (SPEC §5.9c).

The worker leaves every jump and every serve of a video in small files; who the player is and
which set or rally counts is worked out on every read, like the other statistics.
DE: Sprunghöhen und Aufschlagtempo je Spieler, beides Schätzungen. Der Worker legt alle Sprünge
und Aufschläge eines Videos in kleinen Dateien ab; Spieler und Abschnitt werden bei jedem Lesen
bestimmt, wie bei der übrigen Statistik.
"""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import ActionTag, User, Video
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import actions as actions_service
from volleytrack.services import score as score_service
from volleytrack.services import stats as stats_service

JUMPS_FILE = "jumps.json"
SERVES_FILE = "serves.json"

# A block or an attack can come a moment before or after the borders of a rally.
# DE: Ein Block oder Angriff kann kurz neben den Grenzen eines Ballwechsels liegen.
JUMP_SLACK_S = 1.0


def event_measures(
    db: Session,
    user: User,
    storage: Storage,
    event_id: str,
    *,
    set_no: int | None = None,
    rally_id: str | None = None,
) -> dict | None:
    """Jumps and serves of every player of an event, one set or one rally.

    Jumps count during rallies only, unless the event has none (a training). ``outdated``
    names the processed videos from before jumps or serves were measured.
    DE: Sprünge und Aufschläge je Spieler. Sprünge zählen nur in Ballwechseln, außer das Event
    hat keine (Training). ``outdated``: verarbeitete Videos ohne diese Messung.
    """
    score = score_service.event_score(db, user, event_id)
    if score is None:
        return None
    all_rallies = score["rallies"]
    rallies = [
        rally
        for rally in all_rallies
        if (set_no is None or rally["set_no"] == set_no)
        and (rally_id is None or rally["id"] == rally_id)
    ]
    videos = videos_repo.list_videos(db, user.id, event_id)
    # A track is one player in the whole event, whatever part is looked at.
    # DE: Ein Track ist im ganzen Event derselbe Spieler, egal welcher Abschnitt.
    players: dict[str, dict] = {}
    key_of: dict[tuple[str, str], str] = {}
    for key, player in stats_service.event_players(db, user, storage, event_id).items():
        players[key] = {name: player.get(name) for name in ("team_id", "number", "label")}
        for source in player["sources"]:
            key_of.update({(source["video_id"], no): key for no in source["track_ids"]})
    server_of = _tagged_servers(db, user, videos, all_rallies)

    found: dict[str, dict[str, list[dict]]] = {}
    outdated = []
    for video in videos:
        fps = video.fps or 25.0
        jumps, serves = _read(storage, video, JUMPS_FILE), _read(storage, video, SERVES_FILE)
        if video.status == "processed" and (jumps is None or serves is None):
            outdated.append(video.id)
        spans = [
            (r["frame_start"] - JUMP_SLACK_S * fps, r["frame_end"] + JUMP_SLACK_S * fps)
            for r in rallies
            if r["video_id"] == video.id
        ]
        everything = not all_rallies and set_no is None and rally_id is None
        for jump in jumps or []:
            key = key_of.get((video.id, jump["track_id"]))
            inside = any(first <= jump["frame_idx"] <= last for first, last in spans)
            if key is not None and (everything or inside):
                _add(found, key, "jumps", video, fps, jump, "height_m", "error_m")
        for rally in rallies:
            serve = (serves or {}).get(rally["id"]) if rally["video_id"] == video.id else None
            if serve is None:
                continue
            # Who served was tagged by hand: that beats the skeleton next to the ball.
            # DE: Von Hand markierter Aufschläger schlägt das Skelett neben dem Ball.
            tagged = server_of.get(rally["id"])
            if tagged is not None:
                key = f"player:{tagged[0]}:{tagged[1]}"
                players.setdefault(
                    key, {"team_id": tagged[0], "number": tagged[1], "label": f"№{tagged[1]}"}
                )
            else:
                key = key_of.get((video.id, serve["track_id"]))
            if key is not None:
                _add(found, key, "serves", video, fps, serve, "speed_mps", "error_mps")

    return {
        "event_id": event_id,
        "players": {
            key: {
                "key": key,
                **players[key],
                "jumps": _summary(items.get("jumps", [])),
                "serves": _summary(items.get("serves", [])),
            }
            for key, items in found.items()
        },
        "outdated": outdated,
    }


def _tagged_servers(
    db: Session, user: User, videos: list[Video], rallies: list[dict]
) -> dict[str, tuple[str, int]]:
    """Rally id → team and number of the server, where the owner tagged a serve.

    DE: Ballwechsel-ID → Team und Nummer des Aufschlägers, wo ein Aufschlag markiert ist.
    """
    out: dict[str, tuple[str, int]] = {}
    for video in videos:
        own = [rally for rally in rallies if rally["video_id"] == video.id]
        slack = actions_service.RALLY_SLACK_S * (video.fps or 25.0)
        tags = db.scalars(
            select(ActionTag)
            .where(
                ActionTag.video_id == video.id,
                ActionTag.owner_id == user.id,
                ActionTag.kind.in_(("serve", "ace")),
                ActionTag.number.is_not(None),
            )
            .order_by(ActionTag.frame_idx)
        )
        for tag in tags:
            rally = actions_service.rally_at(own, tag.frame_idx, slack)
            if rally is not None:
                out[rally["id"]] = (tag.team_id, tag.number)
    return out


def _read(storage: Storage, video: Video, name: str):
    path = storage.path_for(f"{video.storage_dir}/{name}")
    return json.loads(path.read_text()) if path.exists() else None


def _add(
    found: dict[str, dict[str, list[dict]]],
    key: str,
    kind: str,
    video: Video,
    fps: float,
    item: dict,
    value: str,
    error: str,
) -> None:
    found.setdefault(key, {}).setdefault(kind, []).append(
        {
            "video_id": video.id,
            "t_s": item["frame_idx"] / fps,
            "value": item[value],
            "error": item[error],
        }
    )


def _summary(items: list[dict]) -> dict | None:
    """Count, average and the moments, best first; None when there are none.

    DE: Anzahl, Mittelwert und die Momente, bester zuerst; None, wenn es keine gibt.
    """
    if not items:
        return None
    return {
        "count": len(items),
        "average": sum(item["value"] for item in items) / len(items),
        "moments": sorted(items, key=lambda item: item["value"], reverse=True),
    }
