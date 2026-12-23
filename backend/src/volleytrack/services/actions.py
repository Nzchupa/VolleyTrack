"""Actions tagged by the owner and the numbers from them (SPEC §5.9a).

Tags are the owner's own input: no processing step writes or removes them. Which rally a
tag belongs to and whether it won the point is worked out on every read, so moved rally
borders and corrected points count at once.
DE: Vom Besitzer markierte Aktionen und ihre Statistik. Kein Verarbeitungsschritt ändert
sie. Zu welchem Ballwechsel eine Markierung gehört und ob sie den Punkt brachte, wird bei
jedem Lesen bestimmt; verschobene Grenzen und korrigierte Punkte zählen sofort.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, get_args

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.db.models import ActionTag, User, Video
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import score as score_service

ActionKind = Literal["serve", "reception", "attack", "block", "ace", "error"]
KINDS: tuple[str, ...] = get_args(ActionKind)

# A key is pressed a moment after the ball is down, and detected borders are rough.
# DE: Die Taste kommt kurz nach dem Aufprall, und erkannte Grenzen sind ungenau.
RALLY_SLACK_S = 3.0

COUNTS = (
    "serves",
    "aces",
    "receptions",
    "attacks",
    "attack_points",
    "blocks",
    "block_points",
    "errors",
    "points",
)
# An ace is a serve too, so it is tagged once and counts as both.
# DE: Ein Ass ist auch ein Aufschlag: einmal markiert, zählt es für beides.
COUNTED_AS = {
    "serve": ("serves",),
    "ace": ("serves", "aces", "points"),
    "reception": ("receptions",),
    "attack": ("attacks",),
    "block": ("blocks",),
    "error": ("errors",),
}
WINNING = {"attack": "attack_points", "block": "block_points"}


def list_tags(db: Session, user: User, video_id: str) -> list[ActionTag] | None:
    if videos_repo.get_video(db, user.id, video_id) is None:
        return None
    return _tags(db, user, [video_id])


def _tags(db: Session, user: User, video_ids: Sequence[str]) -> list[ActionTag]:
    return list(
        db.scalars(
            select(ActionTag)
            .where(ActionTag.video_id.in_(video_ids), ActionTag.owner_id == user.id)
            .order_by(ActionTag.frame_idx, ActionTag.created_at)
        )
    )


def create_tag(
    db: Session,
    user: User,
    *,
    video_id: str,
    frame_idx: int,
    kind: ActionKind,
    team_id: str,
    number: int | None,
) -> ActionTag | None:
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None or teams_repo.get_team(db, user.id, team_id) is None:
        return None
    if video.duration_s and video.fps and frame_idx > video.duration_s * video.fps + 1:
        raise ValueError("frame is after the end of the video")
    tag = ActionTag(
        owner_id=user.id,
        video_id=video_id,
        frame_idx=frame_idx,
        kind=kind,
        team_id=team_id,
        number=number,
    )
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return tag


def delete_tag(db: Session, user: User, tag_id: str) -> bool:
    tag = db.scalar(select(ActionTag).where(ActionTag.id == tag_id, ActionTag.owner_id == user.id))
    if tag is None:
        return False
    db.delete(tag)
    db.commit()
    return True


def rally_at(rallies: Sequence[dict], frame_idx: int, slack_frames: float) -> dict | None:
    """The rally of one video that is on at ``frame_idx``, else the closest within the slack.

    DE: Der Ballwechsel eines Videos bei ``frame_idx``, sonst der nächste in Reichweite.
    """

    def away(rally: dict) -> int:
        return max(rally["frame_start"] - frame_idx, frame_idx - rally["frame_end"], 0)

    closest = min(rallies, key=away, default=None)
    return closest if closest is not None and away(closest) <= slack_frames else None


def event_actions(
    db: Session,
    user: User,
    event_id: str,
    *,
    set_no: int | None = None,
    rally_id: str | None = None,
) -> dict | None:
    """Counts per player (team + number) of an event, one set or one rally.

    An attack or block won the point when it is the last tag of a rally its team won; an ace
    always did. ``unknown_points`` counts the rallies that end with an attack or block but
    have no winner entered.
    DE: Anzahlen je Spieler für Event, Satz oder Ballwechsel. Angriff und Block brachten den
    Punkt, wenn sie die letzte Markierung eines gewonnenen Ballwechsels sind, ein Ass immer.
    ``unknown_points``: Ballwechsel mit Angriff oder Block am Ende, aber ohne Gewinner.
    """
    score = score_service.event_score(db, user, event_id)
    if score is None:
        return None
    videos = videos_repo.list_videos(db, user.id, event_id)
    rallies: dict[str, list[dict]] = {video.id: [] for video in videos}
    for rally in score["rallies"]:
        rallies[rally["video_id"]].append(rally)
    slack = {video.id: RALLY_SLACK_S * _fps(video) for video in videos}

    tagged: list[tuple[ActionTag, dict | None]] = []
    last: dict[str, ActionTag] = {}
    for tag in _tags(db, user, list(rallies)):
        rally = rally_at(rallies[tag.video_id], tag.frame_idx, slack[tag.video_id])
        if rally is not None:
            last[rally["id"]] = tag
        if set_no is not None and (rally is None or rally["set_no"] != set_no):
            continue
        if rally_id is not None and (rally is None or rally["id"] != rally_id):
            continue
        tagged.append((tag, rally))

    players: dict[tuple[str, int | None], dict] = {}
    unknown_points = 0
    for tag, rally in tagged:
        row = players.setdefault(
            (tag.team_id, tag.number),
            {"team_id": tag.team_id, "number": tag.number, **dict.fromkeys(COUNTS, 0)},
        )
        for name in COUNTED_AS[tag.kind]:
            row[name] += 1
        if tag.kind in WINNING and rally is not None and last[rally["id"]] is tag:
            if rally["point_team_id"] is None:
                unknown_points += 1
            elif rally["point_team_id"] == tag.team_id:
                row[WINNING[tag.kind]] += 1
                row["points"] += 1
    order = {team_id: i for i, team_id in enumerate((score["team_a_id"], score["team_b_id"]))}
    return {
        "event_id": event_id,
        "players": sorted(
            players.values(),
            key=lambda p: (
                order.get(p["team_id"], len(order)),
                p["team_id"],
                p["number"] is None,
                p["number"] or 0,
            ),
        ),
        "unknown_points": unknown_points,
    }


def _fps(video: Video) -> float:
    return video.fps or 25.0
