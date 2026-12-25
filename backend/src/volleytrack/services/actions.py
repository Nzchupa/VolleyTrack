"""Actions of the players: seen by the program, corrected by the owner (SPEC §5.9a).

Two sources meet here on every read. The program's own finds (``services/plays.py``) are
derived and written anew by every stats run; the owner's tags are stored in the database and no
processing step touches them. A tag replaces what the program saw at the same moment, and the
tag ``none`` says that nothing happened there. Which rally an action belongs to and whether it
won the point is worked out on read, so moved borders and corrected points count at once.
DE: Aktionen der Spieler: vom Programm gesehen, vom Besitzer korrigiert. Beide Quellen kommen
beim Lesen zusammen. Die Funde des Programms werden bei jedem Statistiklauf neu geschrieben,
die Markierungen des Besitzers rührt kein Schritt an. Eine Markierung ersetzt den Fund im
selben Moment; ``none`` heißt, dass dort nichts war. Ballwechsel und Punkt werden beim Lesen
bestimmt; verschobene Grenzen und korrigierte Punkte zählen sofort.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from typing import Literal, get_args

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import ActionTag, Rally, RallyReview, User, Video
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import teams as teams_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import plays as plays_service
from volleytrack.services import score as score_service

ActionKind = Literal[
    "serve", "reception", "set", "attack", "tip", "block", "dig", "over", "ace", "error", "none"
]
KINDS: tuple[str, ...] = get_args(ActionKind)

# A key is pressed a moment after the ball is down, and detected borders are rough.
# DE: Die Taste kommt kurz nach dem Aufprall, und erkannte Grenzen sind ungenau.
RALLY_SLACK_S = 3.0

# A tag this close to a find of the program speaks about the same touch.
# DE: Eine Markierung so nah an einem Fund des Programms meint dieselbe Berührung.
SAME_TOUCH_S = 0.7
# A key pressed late: the last find of the same kind and team before the tag is that touch.
# DE: Späte Taste: der letzte Fund derselben Art und Mannschaft davor ist diese Berührung.
LATE_TAG_S = 2.5
SAME_KIND = {"tip": "attack", "dig": "reception", "ace": "serve"}
# A block follows the attack within a moment, yet they are never one touch.
# DE: Der Block folgt dem Angriff sofort und ist doch nie dieselbe Berührung.
HIT_AND_BLOCK = {"attack", "block"}
# A rally has one serve, so a tagged one replaces the found one wherever it is.
# DE: Ein Ballwechsel hat einen Aufschlag; ein markierter ersetzt den gefundenen überall.
SERVES = ("serve", "ace")

COUNTS = (
    "serves",
    "aces",
    "receptions",
    "sets",
    "digs",
    "attacks",
    "tips",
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
    "set": ("sets",),
    "dig": ("digs",),
    "attack": ("attacks",),
    # A tip is an attack too (DE: eine Finte ist auch ein Angriff).
    "tip": ("attacks", "tips"),
    "over": (),
    "block": ("blocks",),
    "error": ("errors",),
}
WINNING = {"attack": "attack_points", "tip": "attack_points", "block": "block_points"}
# What only the program knows about a touch (DE: was nur das Programm über eine Berührung weiß).
SEEN = ("x_m", "y_m", "z_m", "speed_mps", "side")
# After the winning hit the other side may still have touched the ball, once and in vain.
# DE: Nach dem Punktschlag darf die andere Seite den Ball noch einmal vergeblich berühren.
IN_VAIN = ("reception", "dig", "block")


@dataclass
class Action:
    """One action as shown and counted (DE: eine Aktion, wie gezeigt und gezählt)."""

    id: str
    video_id: str
    frame_idx: int
    kind: str
    team_id: str
    number: int | None
    source: str = "manual"  # manual | auto
    confidence: float | None = None
    rally_id: str | None = None
    # Where the ball was touched, in metres, and how fast it left.
    # DE: Wo der Ball berührt wurde, in Metern, und wie schnell er wegflog.
    x_m: float | None = None
    y_m: float | None = None
    z_m: float | None = None
    speed_mps: float | None = None
    side: int | None = None  # half the team played on (0: y < 9 m)


def list_actions(
    db: Session, user: User, storage: Storage | None, video_id: str
) -> list[Action] | None:
    """Actions of one video in order, the owner's and the program's.

    DE: Aktionen eines Videos der Reihe nach, vom Besitzer und vom Programm.
    """
    video = videos_repo.get_video(db, user.id, video_id)
    if video is None:
        return None
    rallies = [
        {
            "id": r.id,
            "frame_start": r.frame_start,
            "frame_end": r.frame_end,
            "point_team_id": r.point_team_id,
        }
        for r in db.scalars(
            select(Rally)
            .where(Rally.video_id == video.id, Rally.deleted.is_(False))
            .order_by(Rally.frame_start)
        )
    ]
    event = events_repo.get_event(db, user.id, video.event_id)
    teams = (event.team_a_id, event.team_b_id) if event else ()
    checked = checked_rallies(db, user, [video_id])
    return _actions(_tags(db, user, [video_id]), storage, video, rallies, teams, checked)


def checked_rallies(db: Session, user: User, video_ids: Sequence[str]) -> set[str]:
    """Rallies whose list of actions the owner has confirmed as a whole (SPEC §5.9g).

    DE: Ballwechsel, deren Aktionsliste der Besitzer als Ganzes bestätigt hat.
    """
    return set(
        db.scalars(
            select(RallyReview.rally_id).where(
                RallyReview.video_id.in_(video_ids),
                RallyReview.owner_id == user.id,
                RallyReview.actions_checked.is_(True),
            )
        )
    )


def _actions(
    tags: Sequence[ActionTag],
    storage: Storage | None,
    video: Video,
    rallies: Sequence[dict],
    teams: Sequence[str | None],
    checked: set[str],
) -> list[Action]:
    fps = _fps(video)
    out = []
    for tag in tags:
        rally = rally_at(rallies, tag.frame_idx, RALLY_SLACK_S * fps)
        out.append(
            Action(
                id=tag.id,
                video_id=video.id,
                frame_idx=tag.frame_idx,
                kind=tag.kind,
                team_id=tag.team_id,
                number=tag.number,
                rally_id=rally["id"] if rally else None,
            )
        )
    served = {a.rally_id: a for a in out if a.kind in SERVES}
    # When it happened: a key pressed late must not put an attack behind its block.
    # DE: Wann es geschah: eine späte Taste darf den Angriff nicht hinter den Block setzen.
    moment: dict[str, int] = {}
    found: list[Action] = []
    plays = plays_service.load(storage, video) if storage is not None else {}
    for rally in rallies:
        for index, touch in enumerate((plays.get(rally["id"]) or {}).get("touches", [])):
            # The file may name a team that was deleted or changed since.
            # DE: Die Datei kann ein seither gelöschtes oder geändertes Team nennen.
            if touch["team_id"] is None or touch["team_id"] not in teams:
                continue
            if touch["kind"] in SERVES and rally["id"] in served:
                _take_over(served[rally["id"]], touch)
                moment[served[rally["id"]].id] = touch["frame"]
                continue
            found.append(
                Action(
                    id=f"auto:{rally['id']}:{index}",
                    video_id=video.id,
                    frame_idx=touch["frame"],
                    source="auto",
                    rally_id=rally["id"],
                    **{
                        key: touch[key]
                        for key in ("kind", "team_id", "number", "confidence", *SEEN)
                    },
                )
            )
    # The other side needs longer than this to reach a serve. Where the program found none,
    # whatever it found around the tagged one is that serve, misread.
    # DE: Die andere Seite braucht länger bis zum Ball. Fand das Programm keinen Aufschlag, sind
    # Funde rund um den markierten dieser Aufschlag, falsch gelesen.
    gone: set[str] = set()
    for tag in [a for a in out if a.kind in SERVES and a.id not in moment]:
        around = [a for a in found if abs(a.frame_idx - tag.frame_idx) <= SAME_TOUCH_S * fps]
        for touch in sorted(around, key=lambda a: abs(a.frame_idx - tag.frame_idx)):
            _take_over(tag, asdict(touch))
        gone |= {a.id for a in around}
    others = [a for a in out if a.kind not in SERVES]
    for tag, touch in same_touches(others, [a for a in found if a.id not in gone], fps):
        _take_over(tag, asdict(touch))
        moment[tag.id] = touch.frame_idx
        gone.add(touch.id)
    # A confirmed list is complete: what a later run finds on top is not added.
    # DE: Eine bestätigte Liste ist vollständig; spätere Funde kommen nicht dazu.
    out.extend(a for a in found if a.id not in gone and a.rally_id not in checked)
    out.sort(key=lambda a: moment.get(a.id, a.frame_idx))
    winners = {r["id"]: r["point_team_id"] for r in rallies}
    by_rally: dict[str | None, list[Action]] = {}
    for action in out:
        by_rally.setdefault(action.rally_id, []).append(action)
    for rally_id, mine in by_rally.items():
        winner = winners.get(rally_id) if rally_id else None
        hit = winning_hit(mine, winner) if winner else None
        if hit is not None and hit.kind == "serve" and hit.source == "auto":
            hit.kind = "ace"
    return out


def same_touches(
    tags: Sequence[Action], found: Sequence[Action], fps: float
) -> list[tuple[Action, Action]]:
    """Which find of the program each tag speaks about: at most one, and none twice.

    Two touches can follow each other within a moment (attack and block), so a tag replaces
    only its own. The clearest matches are made first, each with the closest find: the very
    same frame, the same action, a corrected kind or team, a key pressed late, both corrected.
    DE: Welchen Fund jede Markierung meint: höchstens einen, und keinen doppelt. Zwei
    Berührungen können sofort aufeinander folgen (Angriff und Block), daher ersetzt eine
    Markierung nur ihre eigene. Die klarsten Paare zuerst, jeweils mit dem nächsten Fund:
    selbes Bild, selbe Aktion, Art oder Team korrigiert, späte Taste, beides korrigiert.
    """
    near, late = SAME_TOUCH_S * fps, LATE_TAG_S * fps
    ordered = sorted(found, key=lambda a: a.frame_idx)
    frames = [a.frame_idx for a in ordered]
    pairs = [
        (tag, touch, tag.frame_idx - touch.frame_idx)
        for tag in tags
        for touch in ordered[
            bisect_left(frames, tag.frame_idx - late) : bisect_right(frames, tag.frame_idx + near)
        ]
    ]

    def same_kind(tag: Action, touch: Action) -> bool:
        return tag.team_id == touch.team_id and _kind(tag) == _kind(touch)

    steps: list[Callable[[Action, Action, int], bool]] = [
        lambda tag, touch, after: after == 0 and tag.team_id == touch.team_id,
        lambda tag, touch, after: abs(after) <= near and same_kind(tag, touch),
        # Only the kind or only the team was read wrongly (DE: nur Art oder nur Team falsch).
        lambda tag, touch, after: (
            abs(after) <= near and (tag.team_id == touch.team_id or _kind(tag) == _kind(touch))
        ),
        lambda tag, touch, after: after > 0 and same_kind(tag, touch),
        # "Nothing happened" names the find it was said of, never one of the other team.
        # DE: „Nichts geschehen“ meint den Fund selbst, nie einen des anderen Teams.
        lambda tag, touch, after: (
            abs(after) <= near
            and tag.kind != "none"
            and {_kind(tag), _kind(touch)} != HIT_AND_BLOCK
        ),
    ]
    out = []
    used: set[str] = set()
    for fits in steps:
        for tag, touch, after in sorted(pairs, key=lambda pair: abs(pair[2])):
            if tag.id not in used and touch.id not in used and fits(tag, touch, after):
                out.append((tag, touch))
                used |= {tag.id, touch.id}
    return out


def _take_over(tag: Action, found: dict) -> None:
    """A tag says what happened, the found touch it replaces where: a confirmed action keeps it.

    DE: Die Markierung sagt, was geschah, der ersetzte Fund, wo: eine bestätigte Aktion behält
    ihren Ort.
    """
    if tag.x_m is None and tag.team_id == found["team_id"]:
        for key in SEEN:
            setattr(tag, key, found[key])


def _kind(action: Action) -> str:
    return SAME_KIND.get(action.kind, action.kind)


def winning_hit(actions: Sequence[Action], winner: str | None) -> Action | None:
    """The serve, attack or block nobody could answer; None if the other side made an error.

    Without a known winner: the hit that would have won the point.
    DE: Aufschlag, Angriff oder Block ohne Antwort; None bei einem Fehler der anderen Seite.
    Ohne bekannten Gewinner: der Schlag, der den Punkt gebracht hätte.
    """
    played = [a for a in actions if a.kind != "none"]
    last = played[-1] if played else None
    if len(played) > 1 and last.kind in IN_VAIN and played[-2].team_id != last.team_id:
        # Nobody knows the winner: a block is then taken as the point itself.
        # DE: Gewinner unbekannt: dann gilt der Block selbst als Punkt.
        if winner != last.team_id if winner else last.kind != "block":
            last = played[-2]
    if last is None or (last.kind not in WINNING and last.kind != "serve"):
        return None
    return last if winner in (None, last.team_id) else None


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


@dataclass
class Played:
    """All actions of an event with what the score knows (DE: alle Aktionen mit Spielstand)."""

    teams: tuple[str | None, str | None]
    videos: list[Video]
    actions: list[Action]
    rallies: dict[str, dict]  # id → rally of the score (number of its set, winner)
    by_rally: dict[str, list[Action]]


def played_actions(
    db: Session, user: User, event_id: str, storage: Storage | None
) -> Played | None:
    score = score_service.event_score(db, user, event_id)
    if score is None:
        return None
    videos = videos_repo.list_videos(db, user.id, event_id)
    rallies: dict[str, list[dict]] = {video.id: [] for video in videos}
    for rally in score["rallies"]:
        rallies[rally["video_id"]].append(rally)
    tags: dict[str, list[ActionTag]] = {video.id: [] for video in videos}
    for tag in _tags(db, user, list(rallies)):
        tags[tag.video_id].append(tag)
    teams = (score["team_a_id"], score["team_b_id"])
    checked = checked_rallies(db, user, list(rallies))
    actions = [
        action
        for video in videos
        for action in _actions(tags[video.id], storage, video, rallies[video.id], teams, checked)
    ]
    by_rally: dict[str, list[Action]] = {}
    for action in actions:
        if action.rally_id is not None:
            by_rally.setdefault(action.rally_id, []).append(action)
    rally_of = {rally["id"]: rally for own in rallies.values() for rally in own}
    return Played(teams, videos, actions, rally_of, by_rally)


def winning_hits(played: Played) -> dict[str, Action]:
    """Rally id → the hit that won it: an ace always, others where the winner is known.

    DE: Ballwechsel-ID → der Punktschlag: ein Ass immer, andere nur bei bekanntem Gewinner.
    """
    hits = {}
    for rally_id, mine in played.by_rally.items():
        winner = played.rallies[rally_id]["point_team_id"]
        hit = next((a for a in mine if a.kind == "ace"), None)
        hit = hit or (winning_hit(mine, winner) if winner else None)
        if hit is not None:
            hits[rally_id] = hit
    return hits


def event_actions(
    db: Session,
    user: User,
    event_id: str,
    storage: Storage | None = None,
    *,
    set_no: int | None = None,
    rally_id: str | None = None,
) -> dict | None:
    """Counts per player (team + number) of an event, one set or one rally.

    An attack or block won the point when the other side could not answer it and its team won
    the rally (``winning_hit``); an ace always did. ``unknown_points`` counts the rallies that
    end with an attack or block but have no winner. ``auto``: actions nobody has checked.
    DE: Anzahlen je Spieler für Event, Satz oder Ballwechsel. Angriff und Block brachten den
    Punkt, wenn die andere Seite sie nicht beantwortete und ihr Team den Ballwechsel gewann;
    ein Ass immer. ``unknown_points``: Ballwechsel mit Angriff oder Block am Ende ohne
    Gewinner. ``auto``: Aktionen, die niemand geprüft hat.
    """
    played = played_actions(db, user, event_id, storage)
    if played is None:
        return None
    rally_of = played.rallies

    def wanted(rally: dict | None) -> bool:
        if set_no is not None and (rally is None or rally["set_no"] != set_no):
            return False
        return rally_id is None or (rally is not None and rally["id"] == rally_id)

    players: dict[tuple[str, int | None], dict] = {}
    auto = 0
    for action in played.actions:
        if action.kind == "none" or not wanted(rally_of.get(action.rally_id or "")):
            continue
        auto += action.source == "auto"
        row = players.setdefault(
            (action.team_id, action.number),
            {"team_id": action.team_id, "number": action.number, **dict.fromkeys(COUNTS, 0)},
        )
        for name in COUNTED_AS[action.kind]:
            row[name] += 1
    unknown_points = 0
    for key, mine in played.by_rally.items():
        rally = rally_of[key]
        hit = winning_hit(mine, rally["point_team_id"]) if wanted(rally) else None
        if hit is None or hit.kind not in WINNING:
            continue
        if rally["point_team_id"] is None:
            # By hand and empty: a replayed rally, nobody's point.
            # DE: Von Hand und leer: ein wiederholter Ballwechsel, niemandes Punkt.
            unknown_points += rally["point_source"] != "manual"
            continue
        row = players[(hit.team_id, hit.number)]
        row[WINNING[hit.kind]] += 1
        row["points"] += 1
    order = {team_id: i for i, team_id in enumerate(played.teams)}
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
        "auto": auto,
    }


def _fps(video: Video) -> float:
    return video.fps or 25.0
