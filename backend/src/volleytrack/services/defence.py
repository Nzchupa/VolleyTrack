"""Holes in the defence: where the ball came down on a team's half and who stood there (SPEC §5.9j).

Works on read from the same touches and endings as the attack map (``shots.py``) and from the
positions of the players. Every ball that came over the net counts once: it either fell
(``falls``) or was played on (``held``). All places are turned so that the team plays upwards.
DE: Lücken in der Abwehr: wo der Ball auf der Hälfte eines Teams aufkam und wer dort stand.
Entsteht beim Lesen aus denselben Berührungen wie die Angriffskarte und aus den Positionen der
Spieler. Jeder Ball über das Netz zählt einmal: Er fiel zu Boden (``falls``) oder wurde
weitergespielt (``held``). Alle Orte sind so gedreht, dass das Team nach oben spielt.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import pyarrow.parquet as pq
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.geometry import COURT_WIDTH_M, NET_Y_M
from volleytrack.db.models import User, Video
from volleytrack.db.repositories.track_edits import non_undone_edits
from volleytrack.services import actions as actions_service
from volleytrack.services import identities as identities_service
from volleytrack.services import plays as plays_service
from volleytrack.services.actions import Action
from volleytrack.services.shots import SHOTS, place_of, point, turned

# Within this distance a player could have reached the ball, or at least had to try.
# DE: In diesem Abstand hätte ein Spieler den Ball erreichen können oder es versuchen müssen.
NEAR_M = 2.0
# A player not seen in the very frame of the landing is looked for this long around it.
# DE: Wer im Bild des Aufpralls fehlt, wird so lange davor und danach gesucht.
AROUND_S = 0.2
# Anything else as the first touch (an attack, a set) means that the real first one was missed,
# and with it the place the ball came to.
# DE: Alles andere als erste Berührung (Angriff, Pass) heißt, dass die echte erste fehlt und
# damit der Ort, an den der Ball kam.
DEFENDING = ("reception", "dig")


def event_defence(
    db: Session,
    user: User,
    event_id: str,
    storage: Storage,
    *,
    set_no: int | None = None,
    rally_id: str | None = None,
) -> dict | None:
    """Balls that fell and balls that were held, of an event, one set or one rally.

    DE: Gefallene und gehaltene Bälle eines Events, Satzes oder Ballwechsels.
    """
    played = actions_service.played_actions(db, user, event_id, storage)
    if played is None:
        return None
    falls: list[dict] = []
    held: list[dict] = []
    for video in played.videos:
        fps = video.fps or 25.0
        plays = plays_service.load(storage, video)
        fallen: list[dict] = []
        for key, mine in played.by_rally.items():
            rally = played.rallies[key]
            if rally["video_id"] != video.id or rally_id not in (None, key):
                continue
            if set_no is not None and rally["set_no"] != set_no:
                continue
            # By hand and empty: a replayed rally, nobody's point, so nobody's hole either.
            # DE: Von Hand und leer: ein wiederholter Ballwechsel, also auch keine Lücke.
            replayed = rally["point_team_id"] is None and rally["point_source"] == "manual"
            ending = None if replayed else (plays.get(key) or {}).get("ending")
            fall = rally_fall(mine, played.teams, rally["point_team_id"], ending)
            if fall is not None:
                fallen.append({"video_id": video.id, "rally_id": key, **fall})
            held += rally_held(mine, rally["point_team_id"], fps)
        standing = _standing(db, storage, video, [fall["frame"] for fall in fallen])
        falls += [_with_players(fall, standing[fall["frame"]], fps) for fall in fallen]
    return {"event_id": event_id, "falls": falls, "held": held, "near_m": NEAR_M}


def rally_fall(
    actions: Sequence[Action],
    teams: Sequence[str | None],
    winner: str | None,
    ending: dict | None,
) -> dict | None:
    """The ball that came down on the half of the team that lost the rally, if one did.

    ``how``: ``untouched``, ``block`` = came off the team's own block, ``touched`` = the team
    had it and could not keep it. A team's own failed attack is no hole in its defence.
    DE: Der Ball, der auf der Hälfte des Verlierers aufkam. ``untouched``: unberührt,
    ``block``: vom eigenen Block, ``touched``: berührt und nicht gehalten. Ein eigener
    misslungener Angriff ist keine Lücke in der Abwehr.
    """
    if ending is None or ending["result"] != "in":
        return None
    played = [a for a in actions if a.kind != "none"]
    team_id = _team_on(played, teams, ending["side"])
    if team_id is None or winner == team_id:
        return None
    touches = [a for a in played if a.kind != "error"]
    last = touches[-1] if touches else None
    if last is not None and last.team_id == team_id:
        if last.kind in SHOTS or last.kind == "over":
            return None
        how = "block" if last.kind == "block" else "touched"
    else:
        erred = bool(played) and played[-1].kind == "error" and played[-1].team_id == team_id
        how = "touched" if erred else "untouched"
    return {
        "team_id": team_id,
        "side": ending["side"],
        "frame": ending["frame"],
        "how": how,
        "seen": ending["seen"],
        "at": turned(ending["x_m"], ending["y_m"], ending["side"]),
        "hit": _hit(next((a for a in reversed(touches) if a.team_id != team_id), None)),
    }


def rally_held(actions: Sequence[Action], winner: str | None, fps: float) -> list[dict]:
    """First touches of a team after which the ball went back over the net or won the point.

    A block alone does not hold a ball; the reception or dig after it does.
    DE: Erste Berührungen eines Teams, nach denen der Ball zurück über das Netz ging oder
    punktete. Ein Block allein hält keinen Ball, erst die Annahme oder Abwehr danach.
    """
    played = [a for a in actions if a.kind not in ("none", "error")]
    out = []
    first: Action | None = None
    hit: Action | None = None  # what the other team did last (DE: letzte Aktion des Gegners)
    for k, action in enumerate(played):
        before = played[k - 1] if k else None
        if before is not None and before.team_id != action.team_id:
            first, hit = None, before
        if first is None and hit is not None and action.kind != "block":
            first = action
        after = played[k + 1] if k + 1 < len(played) else None
        if first is None or (after is not None and after.team_id == action.team_id):
            continue
        sent = action.kind in SHOTS or action.kind == "over"
        if after is None and winner != action.team_id and not sent:
            continue
        if first.kind not in DEFENDING:
            continue
        place = place_of(first, first.side)
        if place is None:
            continue
        out.append(
            {
                "id": first.id,
                "video_id": first.video_id,
                "rally_id": first.rally_id,
                "t_s": round(first.frame_idx / fps, 2),
                "team_id": first.team_id,
                "number": first.number,
                "at": point(_in_half(place)),
                "hit": _hit(hit),
            }
        )
    return out


def _team_on(actions: Sequence[Action], teams: Sequence[str | None], side: int) -> str | None:
    """The team on a half, from any touch of either team (DE: Team auf einer Hälfte)."""
    seen = next((a for a in actions if a.side is not None and a.team_id in teams), None)
    if seen is None or seen.side == side:
        return seen.team_id if seen else None
    return next((team for team in teams if team != seen.team_id), None)


def _hit(action: Action | None) -> dict | None:
    if action is None:
        return None
    return {"kind": action.kind, "team_id": action.team_id, "number": action.number}


def _in_half(place: tuple[float, float]) -> tuple[float, float]:
    return min(max(place[0], 0.0), COURT_WIDTH_M), min(max(place[1], 0.0), NET_Y_M)


def _with_players(fall: dict, players: list[dict], fps: float) -> dict:
    """The fall with the players of its team, closest first (DE: mit den Spielern des Teams)."""
    side, at = fall["side"], fall["at"]
    mine = []
    for player in players:
        if player["team_id"] != fall["team_id"]:
            continue
        place = turned(player["x_m"], player["y_m"], side)
        mine.append(
            {
                "number": player["number"],
                "label": player["label"],
                "at": point(place),
                "away_m": round(math.dist(place, at), 1),
            }
        )
    mine.sort(key=lambda p: p["away_m"])
    return {
        "id": f"fall:{fall['rally_id']}",
        "video_id": fall["video_id"],
        "rally_id": fall["rally_id"],
        "t_s": round(fall["frame"] / fps, 2),
        "team_id": fall["team_id"],
        # Of the closest player, null when nobody was seen or the number is not known.
        # DE: Des nächsten Spielers; null, wenn niemand zu sehen oder die Nummer unbekannt war.
        "number": mine[0]["number"] if mine else None,
        "how": fall["how"],
        "seen": fall["seen"],
        "at": point(_in_half(at)),
        "hit": fall["hit"],
        "players": mine,
    }


def _standing(
    db: Session, storage: Storage, video: Video, frames: Sequence[int]
) -> dict[int, list[dict]]:
    """Who stood where in these frames: every player once, in metres of the whole court.

    DE: Wer in diesen Bildern wo stand: jeder Spieler einmal, in Metern des ganzen Feldes.
    """
    path = storage.path_for(f"{video.storage_dir}/positions.parquet")
    if not frames or not path.exists():
        return {frame: [] for frame in frames}
    around = math.ceil(AROUND_S * (video.fps or 25.0))
    wanted = {f + d for f in frames for d in range(-around, around + 1)}
    rows = pq.read_table(
        path,
        columns=["frame_idx", "track_id", "x_m", "y_m"],
        filters=[("frame_idx", "in", wanted)],
    ).to_pylist()
    info = identities_service.track_info(db, storage, video)
    edits = non_undone_edits(db, video.id)
    who: dict[str, dict | None] = {}
    for track_id in {row["track_id"] for row in rows}:
        track_no = identities_service.resolve_track_no(track_id, edits)
        track = info.get(track_no) if track_no is not None else None
        who[track_id] = track if track and track["player"] else None
    by_frame: dict[int, list[dict]] = {}
    for row in rows:
        by_frame.setdefault(int(row["frame_idx"]), []).append(row)
    out: dict[int, list[dict]] = {}
    for frame in frames:
        players: dict[tuple, dict] = {}
        # The closest frame first; a player with two tracks is still one player.
        # DE: Das nächste Bild zuerst; ein Spieler mit zwei Tracks bleibt ein Spieler.
        for near in sorted(range(frame - around, frame + around + 1), key=lambda f: abs(f - frame)):
            for row in by_frame.get(near, []):
                track = who[row["track_id"]]
                if track is None:
                    continue
                key = (track["team_id"], track["label"])
                players.setdefault(
                    key,
                    {
                        "team_id": track["team_id"],
                        "number": track["number"],
                        "label": track["label"],
                        "x_m": float(row["x_m"]),
                        "y_m": float(row["y_m"]),
                    },
                )
        out[frame] = list(players.values())
    return out
