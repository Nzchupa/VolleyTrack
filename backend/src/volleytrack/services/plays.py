"""What the program saw the players do, and who won the rally (SPEC §5.8b).

The stats step works this out from the ball flight (``cv/touches.py``) and keeps it in
``touches.json`` beside the video: derived, so it is written anew every time. What the owner
entered lives in the database and always counts more; both are brought together on read
(``services/actions.py``).
DE: Was das Programm die Spieler tun sah und wer den Ballwechsel gewann. Der Statistikschritt
leitet es aus dem Ballflug ab und legt es in ``touches.json`` neben das Video. Eingaben des
Besitzers stehen in der Datenbank und gelten immer mehr; beides kommt beim Lesen zusammen.
"""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from volleytrack.core.storage import Storage, write_text_atomic
from volleytrack.cv.geometry import NET_Y_M, Court
from volleytrack.cv.reuse import Kept, key_of
from volleytrack.cv.rules import Person
from volleytrack.cv.touches import (
    SERVE,
    Ending,
    PeopleIndex,
    Touch,
    rally_touches,
    touches_from_json,
    touches_to_json,
)
from volleytrack.db.models import Video

TOUCHES_FILE = "touches.json"
# Places where a rally may have been missed (DE: mögliche übersehene Ballwechsel).
MISSED_FILE = "missed.json"

# The ball is looked at from the toss until it lies on the floor, but never into the next rally.
# DE: Der Ball wird vom Aufwurf bis zum Boden betrachtet, nie bis in den nächsten Ballwechsel.
LEAD_S = 2.0
TAIL_S = 1.5
# After a pause like this a rally in between may have been missed: the next server still says
# more than the landing, but the owner should look. A time-out makes such a pause too; only
# after a set break the next server says nothing.
# DE: Nach so einer Pause kann ein Ballwechsel fehlen: der nächste Aufschlag sagt noch mehr
# als der Aufprall, aber der Besitzer soll hinsehen. Auch eine Auszeit dauert so lange; erst
# nach einer Satzpause sagt der nächste Aufschlag nichts.
SURE_PAUSE_S = 45.0
NEXT_SERVE_S = 75.0
# A serve nobody touched afterwards counts from this height and speed on.
# DE: Ein Aufschlag, den danach niemand berührte, zählt ab dieser Höhe und diesem Tempo.
ALONE_Z_M = 1.8
ALONE_MPS = 9.0
# Later than this a ball hit across is not the serve any more (DE: später kein Aufschlag mehr).
LATEST_SERVE_S = 8.0
# Weaker signs of the serve: the first ball comes over the net this fast, or somebody seen
# hits it from this high up and nobody touches it again.
# DE: Schwächere Zeichen: der erste Ball kommt so schnell übers Netz, oder jemand schlägt ihn
# aus dieser Höhe und keiner berührt ihn mehr.
FAST_MPS = 20.0
HIGH_Z_M = 2.5
WEAK_WITHIN_S = 4.0


@dataclass(frozen=True)
class RallySpan:
    id: str
    frame_start: int
    frame_end: int
    sides: dict[str, int]  # team id → half of the court (0: y < 9 m)
    set_start: bool = False


def windows(rallies: Sequence[RallySpan], fps: float) -> list[tuple[int, int]]:
    out = []
    for k, rally in enumerate(rallies):
        lo = rally.frame_start - round(LEAD_S * fps)
        hi = rally.frame_end + round(TAIL_S * fps)
        if k:
            lo = max(lo, rallies[k - 1].frame_end)
        if k + 1 < len(rallies):
            hi = min(hi, rallies[k + 1].frame_start)
        out.append((max(lo, 0), hi))
    return out


def find_plays(
    rallies: Sequence[RallySpan],
    ball: Sequence[dict],
    people: PeopleIndex,
    court: Court,
    *,
    fps: float,
    width_px: float,
    height_px: float,
    tracks: dict[int, dict],
    kept: Kept | None = None,
) -> dict[str, dict]:
    """Rally id → ``{"touches", "ending", "winner", "server"}``, JSON-ready.

    ``tracks``: track number → its ``team_id``, ``number`` and ``identity``. ``kept``: rallies
    with the same ball and people as in an earlier run are not worked out again.
    DE: ``kept``: Ballwechsel mit demselben Ball und denselben Personen wie in einem früheren
    Lauf werden nicht erneut ausgewertet.
    """
    seen = [p for p in ball if not p.get("interpolated")]
    frames = np.array([int(p["frame_idx"]) for p in seen], dtype=np.int64)
    pixels = np.array([(p["x_px"], p["y_px"]) for p in seen], dtype=np.float64).reshape(-1, 2)
    out: dict[str, dict] = {}
    for rally, (lo, hi) in zip(rallies, windows(rallies, fps), strict=True):
        mine = (frames >= lo) & (frames <= hi)
        sides = {
            no: rally.sides[track["team_id"]]
            for no, track in tracks.items()
            if track.get("team_id") in rally.sides
        }
        touches, ending = _rally_touches(
            frames[mine] / fps,
            pixels[mine],
            people,
            sides,
            court,
            fps=fps,
            size_px=(width_px, height_px),
            kept=kept,
        )
        team_on = _team_on(rally.sides)
        out[rally.id] = {
            "touches": [_touch(t, tracks, team_on, fps) for t in touches],
            "ending": _ending(ending, fps),
            "winner": _winner(ending, touches, team_on),
        }
    _check_with_next_serve(rallies, out, fps)
    return out


# Moments asked about lie between the sightings, at times a little outside.
# DE: Gefragt wird nach Momenten zwischen den Sichtungen, manchmal etwas außerhalb.
ASKED_BESIDE_S = 2.0


def _rally_touches(
    times_s: np.ndarray,
    pixels: np.ndarray,
    people: PeopleIndex,
    sides: dict[int, int],
    court: Court,
    *,
    fps: float,
    size_px: tuple[float, float],
    kept: Kept | None,
) -> tuple[list[Touch], Ending | None]:
    """``rally_touches``, or its result from an earlier run with the same input.

    DE: ``rally_touches`` oder dessen Ergebnis aus einem früheren Lauf mit gleicher Eingabe.
    """
    answer, serving = people.on_sides(sides), people.server_on(sides)
    if kept is None or not len(times_s):
        return rally_touches(
            times_s,
            pixels,
            court,
            width_px=size_px[0],
            height_px=size_px[1],
            people_at=answer,
            server_at=serving,
        )
    lo = math.floor((times_s[0] - ASKED_BESIDE_S) * fps)
    hi = math.ceil((times_s[-1] + ASKED_BESIDE_S) * fps)
    key = key_of("touches", times_s, pixels, size_px, *people.known(lo, hi, sides))
    if key in kept:
        return touches_from_json(kept[key])
    asked: list[float] = []

    def people_at(t_s: float, pixel: np.ndarray) -> list[Person]:
        asked.append(t_s * fps)
        return answer(t_s, pixel)

    def server_at(t_s: float, pixel: np.ndarray, side: int, hit_s: float) -> Person | None:
        asked.extend((t_s * fps, hit_s * fps))
        return serving(t_s, pixel, side, hit_s)

    touches, ending = rally_touches(
        times_s,
        pixels,
        court,
        width_px=size_px[0],
        height_px=size_px[1],
        people_at=people_at,
        server_at=server_at,
    )
    # A question outside the hashed frames: the key does not cover the answer.
    # DE: Eine Frage außerhalb der gehashten Frames: der Schlüssel deckt sie nicht ab.
    if not asked or (lo <= min(asked) and max(asked) <= hi):
        kept[key] = touches_to_json(touches, ending)
    return touches, ending


def _team_on(sides: dict[str, int]) -> dict[int, str]:
    """Half → team, only when the two teams stand on different halves (DE: Hälfte → Team)."""
    halves = {side: team for team, side in sides.items()}
    return halves if len(halves) == len(sides) else {}


def _touch(touch: Touch, tracks: dict[int, dict], team_on: dict[int, str], fps: float) -> dict:
    track = tracks.get(touch.person.track, {}) if touch.person else {}
    return {
        "frame": max(round(touch.t_s * fps), 0),
        "kind": touch.kind,
        "team_id": team_on.get(touch.side) or track.get("team_id"),
        "track_no": touch.person.track if touch.person else None,
        "number": track.get("number"),
        "identity": track.get("identity"),
        # Where that player stood; the ball itself is at x, y, z.
        # DE: Wo dieser Spieler stand; der Ball selbst ist bei x, y, z.
        "stand_m": [round(float(touch.person.x_m), 2), round(float(touch.person.y_m), 2)]
        if touch.person
        else None,
        "side": touch.side,
        "x_m": round(float(touch.place[0]), 2),
        "y_m": round(float(touch.place[1]), 2),
        "z_m": round(float(touch.place[2]), 2),
        "speed_mps": round(touch.speed_mps, 1),
        "confidence": round(touch.confidence, 2),
        "time_sure": touch.time_sure,
    }


def _ending(ending: Ending | None, fps: float) -> dict | None:
    if ending is None:
        return None
    return {
        "frame": round(ending.t_s * fps),
        "result": ending.result,
        "x_m": round(ending.x_m, 2),
        "y_m": round(ending.y_m, 2),
        "side": int(ending.y_m >= NET_Y_M),
        "seen": ending.sure,
    }


def _winner(ending: Ending | None, touches: Sequence[Touch], team_on: dict[int, str]) -> dict:
    """Who won by the place where the ball came down (DE: Gewinner nach dem Aufprallort)."""
    team_id = None
    confidence = 0.0
    if ending is not None and ending.winner_side is not None:
        team_id = team_on.get(ending.winner_side)
        if team_id is not None:
            # On a whole measured set the place alone named the right team in only about 6 of
            # 10 rallies, so without the next serve it stays a case for the review.
            # DE: In einem ganzen vermessenen Satz nannte der Ort allein nur in etwa 6 von 10
            # Ballwechseln das richtige Team; ohne den nächsten Aufschlag bleibt er zu prüfen.
            confidence = (0.65 if ending.sure else 0.5) * (0.5 + 0.5 * touches[-1].confidence)
    return {"team_id": team_id, "by": "landing" if team_id else None, "confidence": confidence}


def _check_with_next_serve(rallies: Sequence[RallySpan], plays: dict[str, dict], fps: float):
    """Whoever serves next won the rally: this confirms, corrects or fills the winner.

    The serve is read from the flight over the net, which is far easier to see than a ball
    on the line; where both disagree the serve counts and the rally is marked as unsure.
    DE: Wer als Nächster aufschlägt, hat gewonnen: das bestätigt, korrigiert oder ergänzt den
    Gewinner. Der Aufschlag über das Netz ist viel leichter zu sehen als ein Ball auf der
    Linie; bei Widerspruch zählt er, und der Ballwechsel gilt als unsicher.
    """
    for rally in rallies:
        plays[rally.id]["server"] = _server(plays[rally.id], rally.frame_start, fps)
    for rally, following in zip(rallies[:-1], rallies[1:], strict=True):
        if not _follow(rally, following, fps):
            continue
        server = plays[following.id]["server"]["team_id"]
        if server is None:
            continue
        sure = (
            plays[following.id]["server"]["sure"]
            and following.frame_start - rally.frame_end <= SURE_PAUSE_S * fps
        )
        winner = plays[rally.id]["winner"]
        if winner["team_id"] is None:
            winner.update(team_id=server, by="next_serve", confidence=0.7 if sure else 0.5)
        elif winner["team_id"] == server:
            winner.update(by="both", confidence=0.95 if sure else 0.75)
        else:
            winner.update(team_id=server, by="next_serve", confidence=0.4)
    for play in plays.values():
        play["winner"]["confidence"] = round(play["winner"]["confidence"], 2)


def _server(play: dict, frame_start: int, fps: float) -> dict:
    """Who served, and whether the flight shows it clearly (DE: wer aufschlug, wie sicher)."""
    touches = play["touches"]
    if not touches or touches[0]["frame"] - frame_start > LATEST_SERVE_S * fps:
        return {"team_id": None, "sure": False}
    team_id = serving_team(play)
    if team_id is not None:
        return {"team_id": team_id, "sure": True}
    first = touches[0]
    if first["frame"] - frame_start > WEAK_WITHIN_S * fps:
        return {"team_id": None, "sure": False}
    if len(touches) > 1:
        served = touches[1]["side"] != first["side"] and first["speed_mps"] >= FAST_MPS
    else:
        served = (
            first["kind"] == SERVE and first["stand_m"] is not None and first["z_m"] >= HIGH_Z_M
        )
    return {"team_id": first["team_id"] if served else None, "sure": False}


def servers(
    rallies: Sequence[RallySpan],
    plays: dict[str, dict],
    behind_line: Sequence[str | None],
    winners: Sequence[str | None],
    fps: float,
) -> list[str | None]:
    """Serving team of every rally (in order), from the best sign there is.

    The flight of the serve counts most, then who won the rally before. Who stands behind the
    end line comes last: referees, line judges and substitutes stand there as well.
    DE: Aufschlagteam jedes Ballwechsels nach dem besten Zeichen: zuerst der Flug des
    Aufschlags, dann der Gewinner davor, zuletzt wer hinter der Grundlinie steht, denn dort
    stehen auch Schiedsrichter, Linienrichter und Auswechselspieler.
    """
    out: list[str | None] = []
    for k, (rally, standing) in enumerate(zip(rallies, behind_line, strict=True)):
        server = ((plays.get(rally.id) or {}).get("server") or {}).get("team_id")
        if server is None and k and _follow(rallies[k - 1], rally, fps):
            server = winners[k - 1]
        out.append(server or standing)
    return out


def _follow(rally: RallySpan, following: RallySpan, fps: float) -> bool:
    """Whether the winner of ``rally`` serves in ``following`` (DE: ob er dort aufschlägt)."""
    pause = following.frame_start - rally.frame_end
    return not following.set_start and pause <= NEXT_SERVE_S * fps


def serving_team(play: dict | None) -> str | None:
    """Team of the serve seen in the ball flight (DE: Team des gesehenen Aufschlags)."""
    first = play["touches"][0] if play and play["touches"] else None
    if first is None or first["kind"] != SERVE:
        return None
    if len(play["touches"]) > 1:
        return first["team_id"] if play["touches"][1]["side"] != first["side"] else None
    # Alone, a "serve" may be a ball rolled back between two rallies; an ace or a serve into the
    # net is hit hard and from high up, and either the server or the landing was seen.
    # DE: Allein kann ein „Aufschlag“ auch ein zurückgerollter Ball sein; ein Ass oder ein
    # Netzaufschlag wird fest und von oben geschlagen, und Aufschläger oder Aufprall waren zu
    # sehen.
    if first["stand_m"] is None and not (play.get("ending") or {}).get("seen"):
        return None
    hard = first["z_m"] >= ALONE_Z_M and first["speed_mps"] >= ALONE_MPS
    return first["team_id"] if hard else None


def path(storage: Storage, video: Video) -> Path:
    return storage.path_for(f"{video.storage_dir}/{TOUCHES_FILE}")


def load(storage: Storage, video: Video) -> dict[str, dict]:
    """Plays per rally id from the last stats run (DE: Aktionen je Ballwechsel-ID)."""
    file = path(storage, video)
    return json.loads(file.read_text()) if file.exists() else {}


def save_missed(
    storage: Storage, video: Video, found: Sequence, plays: dict[str, dict], fps: float
) -> None:
    """Keep possible missed rallies; with a serve in the flight the bounds follow the ball.

    DE: Mögliche übersehene Ballwechsel sichern; mit Aufschlag folgen die Grenzen dem Ball.
    """
    out = []
    for rally in found:
        play = plays.get(rally.id)
        server = serving_team(play)
        start, end = rally.frame_start, rally.frame_end
        if server is not None:
            ending = play.get("ending") or {}
            start = max(0, play["touches"][0]["frame"] - round(fps))
            last = max(play["touches"][-1]["frame"] + round(fps), ending.get("frame", 0))
            end = last + round(0.5 * fps)
        out.append({"frame_start": start, "frame_end": end, "serving_team_id": server})
    write_text_atomic(storage.path_for(f"{video.storage_dir}/{MISSED_FILE}"), json.dumps(out))


def load_missed(storage: Storage, video: Video) -> list[dict]:
    """Possible missed rallies; empty before the next stats run of an older video.

    DE: Mögliche übersehene Ballwechsel; leer, bis ein älteres Video neu berechnet wurde.
    """
    file = storage.path_for(f"{video.storage_dir}/{MISSED_FILE}")
    return json.loads(file.read_text()) if file.exists() else []
