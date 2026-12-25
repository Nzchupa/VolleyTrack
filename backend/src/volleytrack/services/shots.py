"""Attack and serve map, and the quality of the receptions (SPEC §5.9d).

Both are read from the same touches as the counts of ``actions.py``: a shot goes from its own
touch to the next one or to the floor, a reception is as good as the place where the next
touch of its team found the ball. Everything is worked out on read, so corrections count at once.
All places are turned so that the team plays from the lower half upwards.
DE: Karte der Angriffe und Aufschläge und Güte der Annahmen. Ein Schlag geht von seiner
Berührung bis zur nächsten oder bis zum Boden; eine Annahme ist so gut wie der Ort, an dem die
nächste Berührung des Teams den Ball fand. Alles entsteht beim Lesen, Korrekturen zählen sofort.
Alle Orte sind so gedreht, dass das Team von der unteren Hälfte nach oben spielt.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, NET_Y_M
from volleytrack.cv.stats import zone
from volleytrack.db.models import User
from volleytrack.services import actions as actions_service
from volleytrack.services import plays as plays_service
from volleytrack.services.actions import Action, Played

SERVES = actions_service.SERVES
ATTACKS = ("attack", "tip")
SHOTS = (*SERVES, *ATTACKS)

# Between zones 2 and 3, a step off the net: from here a setter can reach every attacker.
# DE: Zwischen Zone 2 und 3, einen Schritt vom Netz: von hier erreicht der Zuspieler alle.
TARGET_M = (6.0, 8.0)
PERFECT_M = 2.0
GOOD_M = 3.5
# Sooner than this it is still the same touch, later one in between was missed.
# DE: Früher ist es noch dieselbe Berührung, später fehlt eine dazwischen.
PASS_S = (0.4, 4.0)

Place = tuple[float, float]


def event_shots(
    db: Session,
    user: User,
    event_id: str,
    storage: Storage,
    *,
    set_no: int | None = None,
    rally_id: str | None = None,
) -> dict | None:
    """Shots and receptions of an event, one set or one rally.

    DE: Schläge und Annahmen eines Events, Satzes oder Ballwechsels.
    """
    played = actions_service.played_actions(db, user, event_id, storage)
    if played is None:
        return None
    shots, receptions = played_shots(played, storage, set_no=set_no, rally_id=rally_id)
    return {"event_id": event_id, "shots": shots, "receptions": receptions, "target": target()}


def target() -> dict:
    """The setter's place and the limits of a good pass (DE: Platz des Zuspielers, Grenzen)."""
    return {
        "x_m": TARGET_M[0],
        "y_m": TARGET_M[1],
        "perfect_m": PERFECT_M,
        "good_m": GOOD_M,
    }


def played_shots(
    played: Played,
    storage: Storage,
    *,
    set_no: int | None = None,
    rally_id: str | None = None,
) -> tuple[list[dict], list[dict]]:
    """Shots and receptions of a loaded event (DE: Schläge und Annahmen eines Events)."""
    endings = {
        key: play.get("ending")
        for video in played.videos
        for key, play in plays_service.load(storage, video).items()
    }
    fps_of = {video.id: video.fps or 25.0 for video in played.videos}
    shots: list[dict] = []
    receptions: list[dict] = []
    for key, mine in played.by_rally.items():
        rally = played.rallies[key]
        if (set_no is not None and rally["set_no"] != set_no) or rally_id not in (None, key):
            continue
        fps = fps_of[rally["video_id"]]
        found = rally_shots(mine, rally["point_team_id"], endings.get(key), fps)
        shots += found[0]
        receptions += found[1]
    return shots, receptions


def rally_shots(
    actions: Sequence[Action], winner: str | None, ending: dict | None, fps: float
) -> tuple[list[dict], list[dict]]:
    """Shots and rated receptions of one rally (DE: Schläge und Annahmen eines Ballwechsels)."""
    played = [a for a in actions if a.kind != "none"]
    hit = actions_service.winning_hit(played, winner) if winner else None
    shots, receptions = [], []
    quality: dict[str, int | None] = {}
    for k, action in enumerate(played):
        after = played[k + 1] if k + 1 < len(played) else None
        if action.kind in SHOTS:
            won = action is hit or action.kind == "ace"
            shot = _shot(action, after, won, winner, ending, fps)
            shots.append(shot | _build_up(played, k, quality, fps))
        elif action.kind == "reception":
            receptions.append(_reception(action, after, winner, ending, fps))
            quality[action.id] = receptions[-1]["quality"]
    return shots, receptions


def _build_up(played: Sequence[Action], k: int, quality: dict[str, int | None], fps: float) -> dict:
    """How the attack ``played[k]`` came about.

    ``phase``: ``reception`` = the first attack after the other team's serve, ``counter`` = any
    later one, None = not known (or a serve). ``pass_quality``: grade of that reception.
    ``setter``: number (or None) of the player whose set was hit, None without a set.
    DE: Wie der Angriff entstand. ``phase``: ``reception`` = erster Angriff nach dem Aufschlag
    des Gegners, ``counter`` = jeder spätere, None = unbekannt. ``setter``: wessen Zuspiel
    geschlagen wurde.
    """
    action = played[k]
    out: dict = {"phase": None, "pass_quality": None, "setter": None}
    if action.kind not in ATTACKS or k == 0:
        return out
    before = played[k - 1]
    if (
        before.kind == "set"
        and before.team_id == action.team_id
        and PASS_S[0] <= (action.frame_idx - before.frame_idx) / fps <= PASS_S[1]
        # Nobody may touch the ball twice in a row: one of the two numbers is wrong.
        # DE: Niemand darf zweimal nacheinander berühren: eine der Nummern ist falsch.
        and (before.number is None or before.number != action.number)
    ):
        out["setter"] = {"number": before.number}
    # Back through the touches of this team since the ball came over.
    # DE: Zurück durch die Berührungen dieses Teams, seit der Ball herüberkam.
    first = k
    while first > 0 and played[first - 1].team_id == action.team_id:
        first -= 1
        if played[first].kind == "reception":
            out["phase"] = "reception"
            out["pass_quality"] = quality.get(played[first].id)
            return out
        if played[first].kind in ATTACKS:
            # Came back from the other side unseen: no longer the attack after the serve.
            # DE: Kam ungesehen von drüben zurück: nicht mehr der Angriff nach dem Aufschlag.
            out["phase"] = "counter"
            return out
    if first == 0:
        # The rally begins with this team, so the serve was not seen, or it was its own.
        # DE: Der Ballwechsel beginnt mit diesem Team: der Aufschlag fehlt oder war der eigene.
        out["phase"] = "counter" if played[0].kind in SERVES else None
    elif played[first - 1].kind in SERVES:
        out["phase"] = "reception"
    else:
        out["phase"] = "counter"
    return out


def _shot(
    action: Action,
    after: Action | None,
    won: bool,
    winner: str | None,
    ending: dict | None,
    fps: float,
) -> dict:
    side = action.side
    start = place_of(action, side)
    if start is not None:
        # The flight is unsure along the court; the rules are not: a serve comes from behind
        # the end line, an attack from the own half.
        # DE: Der Flug ist in Längsrichtung ungenau, die Regeln nicht: ein Aufschlag kommt von
        # hinter der Grundlinie, ein Angriff aus der eigenen Hälfte.
        most = 0.0 if action.kind in ("serve", "ace") else NET_Y_M - 0.2
        start = (min(max(start[0], 0.0), COURT_WIDTH_M), min(start[1], most))
    mistake = after is not None and after.kind == "error" and after.team_id == action.team_id
    end, target = None, None
    # A block that could not keep the ball in play: where it came down says more.
    # DE: Ein Block, der den Ball nicht hielt: der Aufprallort sagt mehr.
    blocked = after is not None and after.kind == "block" and after.team_id != action.team_id
    if after is None or mistake or (won and blocked and ending is not None):
        end = _landing(ending, side)
        if end is not None and ending["result"] == "in" and end[1] >= NET_Y_M:
            target = _target_zone(end)
    elif after.team_id != action.team_id:
        end = place_of(after, side)
        if end is not None:
            # Touched by the other team, so on its side (DE: vom Gegner berührt, also drüben).
            # A block happens at the net, whatever the depth of the flight says.
            # DE: Ein Block geschieht am Netz, egal welche Tiefe der Flug ergibt.
            if blocked:
                end = (end[0], NET_Y_M + 0.2)
            else:
                end = (end[0], max(end[1], NET_Y_M + 0.2))
                target = _target_zone(end)
    if won:
        result = "point"
    elif blocked:
        result = "blocked"
    elif mistake:
        result = "error"
    elif after is None and winner not in (None, action.team_id) and _missed(ending, end):
        result = "error"
    else:
        result = "played"
    return {
        **_who(action, fps),
        "kind": action.kind,
        "result": result,
        "from": point(start),
        "to": point(end),
        "zone": target,
        "speed_mps": action.speed_mps,
    }


def _missed(ending: dict | None, end: Place | None) -> bool:
    """The last shot of a lost rally was the mistake only if the ball did not come down in.

    A ball down on the other half means that a later touch was not seen.
    DE: Der letzte Schlag war nur dann der Fehler, wenn der Ball nicht im Feld drüben aufkam;
    sonst wurde eine spätere Berührung nicht gesehen.
    """
    if ending is None or end is None:
        return False
    return ending["result"] in ("out", "net") or end[1] < NET_Y_M


def _reception(
    action: Action, after: Action | None, winner: str | None, ending: dict | None, fps: float
) -> dict:
    """``quality``: 3 perfect, 2 good, 1 poor or straight over the net, 0 lost, None not known.

    DE: ``quality``: 3 genau, 2 gut, 1 ungenau oder direkt übers Netz, 0 verloren, None
    unbekannt.
    """
    side = action.side
    quality, end = None, None
    if after is None:
        lost = winner not in (None, action.team_id)
        quality = 0 if lost and ending is not None else None
    elif after.kind == "error" and after.team_id == action.team_id:
        quality = 0
    elif PASS_S[0] <= (after.frame_idx - action.frame_idx) / fps <= PASS_S[1]:
        end = place_of(after, side)
        if after.team_id == action.team_id:
            if end is not None:
                away = math.dist(end, TARGET_M)
                quality = 3 if away <= PERFECT_M else 2 if away <= GOOD_M else 1
        elif end is not None and end[1] >= NET_Y_M:
            quality = 1
        else:
            # Touched by the other team on this side of the net: one of the two is wrong.
            # DE: Vom Gegner auf dieser Netzseite berührt: eines von beidem stimmt nicht.
            end = None
    return {
        **_who(action, fps),
        "quality": quality,
        "from": point(place_of(action, side)),
        "to": point(end),
    }


def _who(action: Action, fps: float) -> dict:
    return {
        "id": action.id,
        "video_id": action.video_id,
        "rally_id": action.rally_id,
        "t_s": round(action.frame_idx / fps, 2),
        "team_id": action.team_id,
        "number": action.number,
        "source": action.source,
        "confidence": action.confidence,
    }


def turned(x_m: float, y_m: float, side: int | None) -> Place | None:
    if side is None:
        return None
    return (COURT_WIDTH_M - x_m, COURT_LENGTH_M - y_m) if side else (x_m, y_m)


def place_of(action: Action, side: int | None) -> Place | None:
    if action.x_m is None or action.y_m is None:
        return None
    return turned(action.x_m, action.y_m, side)


def _landing(ending: dict | None, side: int | None) -> Place | None:
    return None if ending is None else turned(ending["x_m"], ending["y_m"], side)


def _target_zone(place: Place) -> int:
    return zone(min(max(place[0], 0.0), COURT_WIDTH_M), place[1])


def point(place: Place | None) -> dict | None:
    return None if place is None else {"x_m": round(place[0], 2), "y_m": round(place[1], 2)}
