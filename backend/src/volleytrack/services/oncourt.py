"""Who was on the court in every rally, for plus-minus and combinations (SPEC §5.9i).

Worked out on every read from the tracks with a jersey number, so a corrected number, a moved
rally and a corrected point count at once. What the rallies say about a player or a group is
added up where it is shown.
DE: Wer in jedem Ballwechsel auf dem Feld stand, für Plus-Minus und Kombinationen. Bei jedem
Lesen aus den Tracks mit Rückennummer bestimmt; Korrekturen zählen also sofort. Aufsummiert
wird bei der Anzeige.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

import numpy as np
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.geometry import COURT_WIDTH_M
from volleytrack.cv.rows import Rows
from volleytrack.db.models import User, Video
from volleytrack.services import actions as actions_service
from volleytrack.services import stats as stats_service

ON_COURT = 6
# Seen between the sidelines for this share of the rally. Substitutes and a libero who waits
# stand beside the court; whoever leaves it is still in the picture as the rally begins.
# DE: So lange zwischen den Seitenlinien gesehen. Wechselspieler und ein wartender Libero stehen
# neben dem Feld; wer es verlässt, ist zu Beginn des Ballwechsels noch im Bild.
MIN_SHARE = 0.25
BESIDE_M = 0.5
# A player missing for so few rallies was overlooked, not replaced: a libero stays on for the
# three rotations of the back row, which take longer.
# DE: Wer nur so wenige Ballwechsel fehlt, wurde übersehen, nicht ersetzt: ein Libero bleibt für
# die drei Rotationen hinten, und die dauern länger.
MAX_BRIDGE = 2

Player = tuple[str, int]  # team id, jersey number


def event_lineups(db: Session, user: User, storage: Storage, event_id: str) -> dict | None:
    """Every rally with its winner and the known players of both teams.

    ``full``: exactly six are known, so whoever is not among them was off the court. Without two
    teams there is no winner and no list.
    DE: Jeder Ballwechsel mit Gewinner und den bekannten Spielern beider Teams. ``full``: genau
    sechs sind bekannt, wer fehlt, war also nicht auf dem Feld.
    """
    played = actions_service.played_actions(db, user, event_id, storage)
    if played is None:
        return None
    teams = played.teams
    out: dict = {"event_id": event_id, "teams": list(teams), "rallies": []}
    if None in teams:
        return out
    rallies = list(played.rallies.values())
    track_of: dict[str, dict[str, Player]] = {video.id: {} for video in played.videos}
    for player in stats_service.event_players(db, user, storage, event_id).values():
        if player["number"] is None or player["team_id"] not in teams:
            continue
        for source in player["sources"]:
            who = (player["team_id"], player["number"])
            track_of[source["video_id"]].update(dict.fromkeys(source["track_ids"], who))
    shares: dict[str, dict[Player, float]] = {}
    for video in played.videos:
        own = [rally for rally in rallies if rally["video_id"] == video.id]
        shares.update(_shares(storage, video, own, track_of[video.id]))
    # The owner's word that somebody played the ball beats what was seen.
    # DE: Hat der Besitzer jemanden am Ball markiert, zählt das mehr als das Gesehene.
    for rally_id, actions in played.by_rally.items():
        for action in actions:
            if action.source == "manual" and action.kind != "none" and action.number is not None:
                shares.setdefault(rally_id, {})[(action.team_id, action.number)] = 1.0

    lineups = {}
    for team_id in teams:
        seen = [
            {
                number: share
                for (team, number), share in shares.get(rally["id"], {}).items()
                if team == team_id and share >= MIN_SHARE
            }
            for rally in rallies
        ]
        lineups[team_id] = known_lineups(seen, [rally["set_no"] for rally in rallies])
    out["rallies"] = [
        {
            "id": rally["id"],
            "video_id": rally["video_id"],
            "t_s": rally["frame_start"] / rally["fps"],
            "set_no": rally["set_no"],
            "points_after": rally["points_after"],
            "point_team_id": rally["point_team_id"],
            # Nobody's point by the owner's word (DE: laut Besitzer niemandes Punkt).
            "replayed": rally["point_team_id"] is None and rally["point_source"] == "manual",
            "lineups": {team_id: lineups[team_id][index] for team_id in teams},
        }
        for index, rally in enumerate(rallies)
    ]
    return out


def known_lineups(seen: Sequence[dict[int, float]], sets: Sequence[int]) -> list[dict]:
    """The players of one team per rally, from the share of each rally they were seen for.

    More than six at once means a wrong number: the six seen longest stay, but the list is not
    ``full``. A gap of at most ``MAX_BRIDGE`` rallies inside a set is filled when there is room
    for everybody it could be.
    DE: Die Spieler eines Teams je Ballwechsel. Mehr als sechs zugleich heißt: eine Nummer ist
    falsch; die sechs am längsten Gesehenen bleiben, aber ohne ``full``. Eine Lücke von höchstens
    ``MAX_BRIDGE`` Ballwechseln im Satz wird gefüllt, wenn alle Infragekommenden Platz haben.
    """
    out = []
    for index, shares in enumerate(seen):
        numbers = sorted(shares, key=lambda number: (-shares[number], number))[:ON_COURT]
        missing = {
            number
            for before in range(max(index - MAX_BRIDGE, 0), index)
            for after in range(index + 1, min(before + MAX_BRIDGE + 2, len(seen)))
            if sets[before] == sets[index] == sets[after]
            for number in seen[before].keys() & seen[after].keys() - shares.keys()
        }
        if len(numbers) + len(missing) <= ON_COURT:
            numbers += missing
        out.append(
            {
                "numbers": sorted(numbers),
                "full": len(numbers) == ON_COURT and len(shares) <= ON_COURT,
            }
        )
    return out


def _shares(
    storage: Storage, video: Video, rallies: Sequence[dict], track_of: dict[str, Player]
) -> dict[str, dict[Player, float]]:
    """Rally id → player → share of the rally's frames in which they stood on the court.

    DE: Ballwechsel-ID → Spieler → Anteil der Bilder, in denen er auf dem Feld stand.
    """
    path = storage.path_for(f"{video.storage_dir}/positions.parquet")
    if not path.exists() or not rallies or not track_of:
        return {}
    rows = Rows.read(path, ["frame_idx", "track_id", "x_m"]).sorted_by("frame_idx")
    frames = rows.column("frame_idx")
    out = {}
    for rally in rallies:
        first = np.searchsorted(frames, rally["frame_start"], side="left")
        last = np.searchsorted(frames, rally["frame_end"], side="right")
        part = rows.take(np.arange(first, last))
        # Counted against the frames that have anybody: some presets skip frames.
        # DE: Gemessen an Bildern mit irgendwem: manche Voreinstellungen lassen Bilder aus.
        total = len(np.unique(part.column("frame_idx")))
        x_m = part.column("x_m")
        part = part.take((x_m >= -BESIDE_M) & (x_m <= COURT_WIDTH_M + BESIDE_M))
        # Tracks of one player can overlap (DE: Tracks eines Spielers können sich überlappen).
        spots = {
            (frame, track_of[track])
            for frame, track in zip(
                part.column("frame_idx").tolist(), part.column("track_id").tolist(), strict=True
            )
            if track in track_of
        }
        counts = Counter(player for _, player in spots)
        out[rally["id"]] = {player: count / total for player, count in counts.items()}
    return out
