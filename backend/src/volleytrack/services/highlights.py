"""Which rallies are worth showing, and the actions to cut a reel from (SPEC §5.12b).

A plain sum of points with named reasons, not a learned taste: the owner sees why a rally was
picked and can drop it. Nothing is stored; corrected points and actions count at once.
DE: Welche Ballwechsel sehenswert sind und aus welchen Aktionen man schneiden kann. Eine
einfache Punktsumme mit genannten Gründen; der Besitzer sieht, warum etwas gewählt wurde.
Nichts wird gespeichert, Korrekturen gelten sofort.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import User
from volleytrack.services import actions as actions_service
from volleytrack.services.actions import Action
from volleytrack.services.score import set_target

# A serve and one attack take about 5 s; from there every 5 s are a point, up to 3.
# DE: Aufschlag und ein Angriff dauern etwa 5 s; danach zählen je 5 s einen Punkt, bis 3.
SHORT_S, LENGTH_STEP_S, LENGTH_MAX = 5.0, 5.0, 3.0
LONG_S = 12.0  # called "long" from here on (DE: ab hier „lang“)
DIG, MANY_DIGS, DIG_MAX = 0.6, 2, 2.4
ATTACK, ATTACK_MAX = 0.4, 2.0
WINNER = {"ace": 2.0, "serve": 2.0, "block": 2.0, "attack": 1.5, "tip": 1.5}
SET_END, TIGHT = 2.0, 1.0
# "Tight": a point or less apart with at most five points to go.
# DE: „Eng“: höchstens ein Punkt Abstand, höchstens fünf Punkte bis zum Satzende.
TIGHT_LEFT, TIGHT_GAP = 5, 1


def rate_rally(rally: dict, actions: Sequence[Action], hit: Action | None) -> dict:
    """Score and reasons of one rally. Unsure finds of the program count for less.

    DE: Wertung und Gründe eines Ballwechsels. Unsichere Funde des Programms zählen weniger.
    """
    reasons: list[str] = []
    length_s = (rally["frame_end"] - rally["frame_start"]) / rally["fps"]
    score = min(max(length_s - SHORT_S, 0.0) / LENGTH_STEP_S, LENGTH_MAX)
    if length_s >= LONG_S:
        reasons.append("long")

    digs = sum(_trust(a) for a in actions if a.kind == "dig")
    score += min(DIG * digs, DIG_MAX)
    if digs >= MANY_DIGS:
        reasons.append("defence")
    attacks = sum(_trust(a) for a in actions if a.kind in ("attack", "tip"))
    score += min(ATTACK * max(attacks - 1, 0.0), ATTACK_MAX)

    if hit is not None:
        score += WINNER[hit.kind] * _trust(hit)
        reasons.append("ace" if hit.kind == "serve" else hit.kind)
    if rally.get("set_ended"):
        score += SET_END
        reasons.append("set_end")
    elif rally.get("points_before") is not None:
        a, b = rally["points_before"]
        if max(a, b) >= set_target(rally["set_no"]) - TIGHT_LEFT and abs(a - b) <= TIGHT_GAP:
            score += TIGHT
            reasons.append("tight")
    return {
        "id": rally["id"],
        "score": round(score, 2),
        "length_s": round(length_s, 1),
        "reasons": reasons,
    }


def _trust(action: Action) -> float:
    return 1.0 if action.confidence is None else action.confidence


def event_highlights(db: Session, user: User, storage: Storage, event_id: str) -> dict | None:
    match = actions_service.match_actions(db, user, event_id, storage)
    if match is None:
        return None
    score, actions = match
    actions = [a for a in actions if a.kind != "none"]
    hits = actions_service.winning_hits(score, actions)
    by_rally: dict[str | None, list[Action]] = {}
    for action in actions:
        by_rally.setdefault(action.rally_id, []).append(action)
    won = {hit.id for hit in hits.values()}
    return {
        "rallies": [
            rate_rally(rally, by_rally.get(rally["id"], []), hits.get(rally["id"]))
            for rally in score["rallies"]
        ],
        "actions": [
            {
                "id": a.id,
                "video_id": a.video_id,
                "frame_idx": a.frame_idx,
                "kind": a.kind,
                "team_id": a.team_id,
                "number": a.number,
                "rally_id": a.rally_id,
                "source": a.source,
                "confidence": a.confidence,
                "won": a.id in won,
            }
            for a in actions
        ],
    }
