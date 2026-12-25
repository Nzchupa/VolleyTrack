"""Rallies the program is not sure about, and the owner's answers (SPEC §5.9g).

Only a few rallies of a match deserve a second look. The doubt is worked out on every read from
the point winner and the action that brought the point; one answer settles a rally. Answers go
where the owner's word always goes (point winner by hand, tags), so they count in every
statistic and survive processing; ``rally_reviews`` adds what the program had seen before.
DE: Ballwechsel, bei denen das Programm unsicher ist, und die Antworten des Besitzers. Der
Zweifel wird bei jedem Lesen aus Punktgewinner und Punktaktion bestimmt; eine Antwort erledigt
den Ballwechsel. Sie steht dort, wo Eingaben immer stehen, zählt also überall und überlebt jede
Verarbeitung; ``rally_reviews`` ergänzt, was das Programm vorher sah.
"""

from __future__ import annotations

from typing import Literal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import ActionTag, Rally, RallyReview, User, Video
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import actions as actions_service
from volleytrack.services import jobs as jobs_service
from volleytrack.services import plays as plays_service
from volleytrack.services import rallies as rallies_service
from volleytrack.services import score as score_service

Verdict = Literal["point", "no_point", "not_rally"]

# A landing alone needs a ball seen on the floor and a clear last touch to pass; the next serve
# alone just passes. On the hand-labelled rallies the only wrong winner lay below this.
# DE: Ein Aufprall allein braucht einen gesehenen Bodenkontakt und eine klare letzte Berührung;
# der nächste Aufschlag allein reicht gerade. Der einzige falsche Gewinner der von Hand
# markierten Ballwechsel lag darunter.
SURE_WINNER = 0.7
# The next serve against the landing (``plays._check_with_next_serve``).
# DE: Der nächste Aufschlag widerspricht dem Aufprall.
CONFLICT = 0.5
# Only for the action that brought the point: nearly every rally has some unsure touch.
# DE: Nur für die Punktaktion: fast jeder Ballwechsel hat irgendeine unsichere Berührung.
SURE_ACTION = 0.6


def event_review(db: Session, user: User, storage: Storage, event_id: str) -> dict | None:
    """Doubtful rallies of an event in order of play, and how many are settled already.

    DE: Unsichere Ballwechsel eines Events in Spielreihenfolge und wie viele erledigt sind.
    """
    score = score_service.event_score(db, user, event_id)
    if score is None:
        return None
    out = {
        "event_id": event_id,
        "team_a_id": score["team_a_id"],
        "team_b_id": score["team_b_id"],
        "needs_teams": bool(score.get("needs_teams")),
        "rallies": len(score["rallies"]),
        "reviewed": 0,
        "doubtful": [],
    }
    if out["needs_teams"] or not score["rallies"]:
        return out
    videos = {v.id: v for v in videos_repo.list_videos(db, user.id, event_id)}
    plays = {video_id: plays_service.load(storage, v) for video_id, v in videos.items()}
    played = actions_service.played_actions(db, user, event_id, storage)
    by_rally = played.by_rally if played else {}
    reviewed = set(
        db.scalars(
            select(RallyReview.rally_id).where(
                RallyReview.video_id.in_(videos), RallyReview.owner_id == user.id
            )
        )
    )
    for no, rally in enumerate(score["rallies"], start=1):
        # A point cleared later opens the question again.
        # DE: Ein später gelöschter Punkt öffnet die Frage wieder.
        if rally["id"] in reviewed and rally["point_source"] == "manual":
            out["reviewed"] += 1
            continue
        play = plays[rally["video_id"]].get(rally["id"])
        reasons = doubts(
            rally["point_team_id"], rally["point_source"], play, by_rally.get(rally["id"], [])
        )
        # Without the picture there is nothing to check (DE: ohne Bild nichts zu prüfen).
        if not reasons or videos[rally["video_id"]].media_deleted:
            continue
        ending = (play or {}).get("ending") or {}
        out["doubtful"].append(
            {
                "id": rally["id"],
                "no": no,
                "video_id": rally["video_id"],
                "fps": rally["fps"],
                "frame_start": rally["frame_start"],
                "frame_end": rally["frame_end"],
                "set_no": rally["set_no"],
                "points_before": rally["points_before"],
                "point_team_id": rally["point_team_id"],
                "winner_by": ((play or {}).get("winner") or {}).get("by"),
                "result": ending.get("result"),
                "reasons": reasons,
            }
        )
    return out


def doubts(
    point_team_id: str | None,
    point_source: str | None,
    play: dict | None,
    actions: list[actions_service.Action],
) -> list[str]:
    """Why a rally should be looked at; empty when the program is sure.

    DE: Warum ein Ballwechsel geprüft werden sollte; leer, wenn das Programm sicher ist.
    """
    reasons = []
    if point_source != "manual":
        winner = (play or {}).get("winner") or {}
        confidence = winner.get("confidence") or 0.0
        if point_team_id is None:
            reasons.append("no_winner")
        elif winner.get("by") == "next_serve" and confidence < CONFLICT:
            reasons.append("conflict")
        elif confidence < SURE_WINNER:
            reasons.append("winner")
    hit = actions_service.winning_hit(actions, point_team_id) if point_team_id else None
    if hit is not None and hit.source == "auto" and (hit.confidence or 0.0) < SURE_ACTION:
        reasons.append("action")
    return reasons


def answer(
    db: Session,
    user: User,
    storage: Storage,
    rally_id: str,
    *,
    verdict: Verdict,
    point_team_id: str | None = None,
    actions_checked: bool = False,
) -> RallyReview | None:
    """Settle a rally: who won it, that nobody did, or that it was none.

    With ``actions_checked`` the actions as listed become the owner's own. A second answer
    replaces the first one but keeps what the program had seen.
    DE: Ballwechsel erledigen: wer gewann, niemand, oder es war keiner. Mit
    ``actions_checked`` werden die gelisteten Aktionen zu denen des Besitzers. Eine zweite
    Antwort ersetzt die erste, behält aber die Fassung des Programms.
    """
    rally = rallies_service.get_rally(db, user, rally_id)
    if rally is None:
        return None
    if (verdict == "point") != (point_team_id is not None):
        raise ValueError("a point needs a team, the other answers have none")
    if point_team_id is not None:
        rallies_service.check_event_team(db, rally, point_team_id)
    review = _get(db, user, rally_id)
    if review is None:
        review = RallyReview(
            owner_id=user.id,
            video_id=rally.video_id,
            rally_id=rally.id,
            found=_found(db, user, storage, rally),
            tag_ids=[],
            actions_checked=False,
        )
        db.add(review)
    else:
        review.found = {**review.found, "earlier": _state(review, rally)}
    review.verdict = verdict
    _set_deleted(db, storage, rally, verdict == "not_rally")
    if verdict != "not_rally":
        # "manual" without a team: nobody's point, and no later run fills it.
        # DE: „manual“ ohne Team: niemandes Punkt, und kein späterer Lauf füllt ihn.
        rally.point_team_id, rally.point_source = point_team_id, "manual"
    # Listed only now: who won decides whether a serve was an ace.
    # DE: Erst jetzt gelistet: der Gewinner entscheidet, ob ein Aufschlag ein Ass war.
    db.flush()
    actions_checked = actions_checked and verdict != "not_rally"
    if actions_checked:
        review.tag_ids = [*review.tag_ids, *_keep_actions(db, user, storage, rally)]
    # Last, because a confirmed list shows nothing but tags.
    # DE: Zuletzt, denn eine bestätigte Liste zeigt nur noch Markierungen.
    review.actions_checked = actions_checked or review.actions_checked
    db.commit()
    db.refresh(review)
    return review


def _keep_actions(db: Session, user: User, storage: Storage, rally: Rally) -> list[str]:
    """Turn the found actions of a rally into tags (DE: Funde in Markierungen umwandeln)."""
    listed = actions_service.list_actions(db, user, storage, rally.video_id) or []
    tags = [
        ActionTag(
            owner_id=user.id,
            video_id=rally.video_id,
            frame_idx=action.frame_idx,
            kind=action.kind,
            team_id=action.team_id,
            number=action.number,
        )
        for action in listed
        if action.rally_id == rally.id and action.source == "auto"
    ]
    db.add_all(tags)
    db.flush()
    return [tag.id for tag in tags]


def _set_deleted(db: Session, storage: Storage, rally: Rally, deleted: bool) -> None:
    """Hide or bring back a rally; its neighbours and its own touches are looked at again.

    DE: Ballwechsel aus- oder einblenden; Nachbarn und eigene Berührungen werden neu ermittelt.
    """
    if rally.deleted != deleted:
        rally.deleted = deleted
        jobs_service.add_stats_job(db, storage, db.get(Video, rally.video_id))


def take_back(db: Session, user: User, storage: Storage, rally_id: str) -> bool:
    """Undo the last answer: the rally is as it was before, by the program or the owner.

    DE: Letzte Antwort zurücknehmen: der Ballwechsel ist wie davor, vom Programm oder Besitzer.
    """
    rally = rallies_service.get_rally(db, user, rally_id)
    review = _get(db, user, rally_id)
    if rally is None or review is None:
        return False
    earlier = review.found.get("earlier")
    before = earlier or review.found
    _set_deleted(db, storage, rally, before.get("deleted", False))
    rally.point_team_id = before["point_team_id"]
    rally.point_source = before["point_source"]
    kept = set(earlier["tag_ids"]) if earlier else set()
    made = [tag_id for tag_id in review.tag_ids if tag_id not in kept]
    db.execute(delete(ActionTag).where(ActionTag.id.in_(made), ActionTag.owner_id == user.id))
    if earlier is None:
        db.delete(review)
    else:
        review.verdict, review.actions_checked = earlier["verdict"], earlier["actions_checked"]
        review.tag_ids = earlier["tag_ids"]
        found = {key: value for key, value in review.found.items() if key != "earlier"}
        review.found = found | ({"earlier": earlier["earlier"]} if earlier["earlier"] else {})
    db.commit()
    return True


def _get(db: Session, user: User, rally_id: str) -> RallyReview | None:
    return db.scalar(
        select(RallyReview).where(RallyReview.rally_id == rally_id, RallyReview.owner_id == user.id)
    )


def _state(review: RallyReview, rally: Rally) -> dict:
    """What a new answer replaces, so that it can be taken back alone.

    DE: Was eine neue Antwort ersetzt, damit sie allein zurückgenommen werden kann.
    """
    return {
        "verdict": review.verdict,
        "actions_checked": review.actions_checked,
        "tag_ids": list(review.tag_ids),
        "point_team_id": rally.point_team_id,
        "point_source": rally.point_source,
        "deleted": rally.deleted,
        "earlier": review.found.get("earlier"),
    }


def _found(db: Session, user: User, storage: Storage, rally: Rally) -> dict:
    """The program's version of a rally (DE: die Fassung des Programms)."""
    play = plays_service.load(storage, db.get(Video, rally.video_id)).get(rally.id)
    listed = actions_service.list_actions(db, user, storage, rally.video_id) or []
    return {
        "frame_start": rally.frame_start,
        "frame_end": rally.frame_end,
        "source": rally.source,
        "point_team_id": rally.point_team_id,
        "point_source": rally.point_source,
        "play": play,
        "reasons": doubts(
            rally.point_team_id,
            rally.point_source,
            play,
            [a for a in listed if a.rally_id == rally.id],
        ),
    }
