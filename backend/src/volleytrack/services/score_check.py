"""Where points were lost, told by the real score of the sets (SPEC §5.8d).

The owner enters how the sets really ended. The difference to the counted points says how many
rallies are wrong and for which team; pauses, serves and unsure winners say where to look first.
Nothing is corrected by itself: every place is answered by the owner.
DE: Wo Punkte verloren gingen, ermittelt aus dem echten Satzergebnis. Der Unterschied zu den
gezählten Punkten sagt, wie viele Ballwechsel falsch sind und für welches Team; Pausen,
Aufschläge und unsichere Gewinner sagen, wo man zuerst nachsehen sollte. Nichts wird von selbst
korrigiert: jede Stelle beantwortet der Besitzer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise
from statistics import median

from sqlalchemy import delete
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.cv.missed import EDGE_S, ROOM, usual_pause_s
from volleytrack.db.models import Setting, User
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import plays as plays_service
from volleytrack.services import rallies as rallies_service
from volleytrack.services import score as score_service
from volleytrack.services.settings import REAL_SCORE

MAX_SETS = 5
MAX_POINTS = 99

# How likely a place explains the difference; first guesses, not measured on whole matches.
# DE: Wie wahrscheinlich eine Stelle den Unterschied erklärt; Schätzwerte, nicht gemessen.
HIGH, MEDIUM = 0.7, 0.4
WORTH_ASKING = 0.15

# Costs for finding the set borders, in points of difference (DE: Kosten in Punkten).
FORCED = 1000.0
LONG_BREAK_S = 180.0
BREAK_WORTH = 10.0
FILE_WORTH = 6.0
REST_COST = 6.0


@dataclass
class Item:
    """One rally with what tells whether the points around it are right.

    ``winner``/``server``: 0 = team A, 1 = team B; ``server`` only when really seen or entered,
    not when it just follows from the point before.
    DE: Ein Ballwechsel mit allem, was für die Punkte ringsum spricht. ``server`` nur, wenn
    wirklich gesehen oder eingegeben, nicht aus dem vorigen Punkt gefolgert.
    """

    id: str
    video_id: str
    start_s: float
    end_s: float
    winner: int | None = None
    server: int | None = None
    # Winner entered by hand; without a team it says that nobody won.
    # DE: Gewinner von Hand; ohne Team heißt das: niemand gewann.
    manual: bool = False
    confidence: float | None = None
    # The next serve contradicts the landing (DE: Aufschlag widerspricht dem Aufprall).
    conflict: bool = False
    touches: bool = True
    # True/False: a set does / does not start here; None: open.
    starts_set: bool | None = None


@dataclass
class Missed:
    """A possible rally between the found ones (DE: möglicher Ballwechsel dazwischen)."""

    video_id: str
    start_s: float
    end_s: float
    server: int | None = None


@dataclass
class Place:
    """A place to look at. ``index``: the rally itself, or the one after the pause.

    DE: Eine Stelle zum Nachsehen. ``index``: der Ballwechsel selbst oder der nach der Pause.
    """

    kind: str  # 'missed' | 'no_winner' | 'long' | 'winner' | 'extra'
    set_no: int
    index: int
    video_id: str
    start_s: float
    end_s: float
    chance: float
    reasons: list[str]
    points: tuple[int, int]
    team: int | None = None
    found: Missed | None = None


@dataclass
class SetCheck:
    set_no: int
    first: int
    end: int  # index after the last rally
    real: tuple[int, int]
    counted: tuple[int, int]
    places: list[Place] = field(default_factory=list)

    @property
    def missing(self) -> tuple[int, int]:
        return tuple(max(r - c, 0) for r, c in zip(self.real, self.counted, strict=True))

    @property
    def surplus(self) -> tuple[int, int]:
        return tuple(max(c - r, 0) for r, c in zip(self.real, self.counted, strict=True))


def split_sets(items: list[Item], real: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Rallies ``[first, end)`` of each entered set: long breaks and points that fit decide.

    By the rules alone one lost point is enough to move every later set border.
    DE: Ballwechsel jedes eingegebenen Satzes: lange Pausen und passende Punkte entscheiden.
    Nach den Regeln allein verschiebt schon ein verlorener Punkt alle späteren Satzgrenzen.
    """
    n = len(items)
    won = [[0], [0]]
    forced = [0]
    for item in items:
        for team in (0, 1):
            won[team].append(won[team][-1] + (item.winner == team))
        forced.append(forced[-1] + (item.starts_set is True))

    def border(i: int) -> float:
        if i in (0, n):
            return 0.0
        if items[i].starts_set is not None:
            return -FORCED if items[i].starts_set else FORCED
        if items[i - 1].video_id != items[i].video_id:
            return -FILE_WORTH
        pause = items[i].start_s - items[i - 1].end_s
        return -BREAK_WORTH * min(pause, LONG_BREAK_S) / LONG_BREAK_S

    borders = [border(i) for i in range(n + 1)]

    def fit(i: int, j: int, set_no: int) -> float:
        cost = 0.0
        for team in (0, 1):
            off = real[set_no - 1][team] - (won[team][j] - won[team][i])
            cost += off if off >= 0 else -2 * off
        if j > i:
            cost += FORCED * (forced[j] - forced[i + 1])
            winner = score_service.set_is_won(real[set_no - 1], set_no)
            if winner is not None and items[j - 1].winner == 1 - winner:
                cost += 1.0
        return cost

    best: list[tuple[float, tuple[int, ...]]] = [(fit(0, j, 1), (0, j)) for j in range(n + 1)]
    for set_no in range(2, len(real) + 1):
        best = [
            min(
                (best[i][0] + (borders[i] if j > i else 0.0) + fit(i, j, set_no), (*best[i][1], j))
                for i in range(j + 1)
            )
            for j in range(n + 1)
        ]
    # Rallies after the entered sets are possible: the owner may have entered only the first.
    # DE: Ballwechsel nach den eingegebenen Sätzen sind möglich.
    cuts = min(
        (cost + (REST_COST + borders[j] if j < n else 0.0), c) for j, (cost, c) in enumerate(best)
    )[1]
    return list(zip(cuts[:-1], cuts[1:], strict=True))


def check_sets(
    items: list[Item],
    real: list[tuple[int, int]],
    missed: list[Missed],
    lengths_s: dict[str, float],
) -> list[SetCheck]:
    """Compare every entered set and list the places that may explain a difference.

    ``lengths_s``: length per video. Rallies are in order of play.
    DE: Jeden eingegebenen Satz vergleichen und Stellen listen, die einen Unterschied erklären.
    """
    spans = split_sets(items, real)
    usual = usual_pause_s(
        [
            b.start_s - a.end_s
            for first, end in spans
            for a, b in pairwise(items[first:end])
            if a.video_id == b.video_id
        ]
    )
    rally_s = median([i.end_s - i.start_s for i in items]) if items else 0.0
    out = []
    for set_no, (first, end) in enumerate(spans, start=1):
        counted = tuple(sum(i.winner == team for i in items[first:end]) for team in (0, 1))
        check = SetCheck(set_no, first, end, real[set_no - 1], counted)
        places: list[Place] = []
        if sum(check.missing):
            places += _missing_places(items, check, missed, lengths_s, usual, rally_s)
        if sum(check.surplus):
            places += _surplus_places(items, check)
        check.places = sorted(
            (p for p in places if p.chance >= WORTH_ASKING), key=lambda p: (-p.chance, p.index)
        )
        out.append(check)
    return out


def _points_before(items: list[Item], check: SetCheck, index: int) -> tuple[int, int]:
    before = items[check.first : index]
    return (sum(i.winner == 0 for i in before), sum(i.winner == 1 for i in before))


def _missing_places(
    items: list[Item],
    check: SetCheck,
    missed: list[Missed],
    lengths_s: dict[str, float],
    usual_s: float,
    rally_s: float,
) -> list[Place]:
    out: list[Place] = []

    def add(kind, index, video_id, start_s, end_s, chance, reasons, team=None, found=None):
        # A point for the team that lacks none explains less.
        # DE: Ein Punkt für das Team, dem keiner fehlt, erklärt weniger.
        if team is not None and not check.missing[team]:
            chance *= 0.5
        points = _points_before(items, check, index)
        out.append(
            Place(kind, check.set_no, index, video_id, start_s, end_s, min(chance, 0.95),
                  reasons, points, team, found)
        )  # fmt: skip

    def found_in(video_id: str, lo: float, hi: float) -> Missed | None:
        inside = [m for m in missed if m.video_id == video_id and m.start_s >= lo and m.end_s <= hi]
        return min(inside, key=lambda m: (m.server is None, m.start_s), default=None)

    def pause(index, video_id, lo, hi, chance, reasons, team=None, serve_chance=0.8):
        if hi <= lo:
            return
        found = found_in(video_id, lo, hi)
        if found is not None and found.server is not None:
            chance = max(chance, serve_chance)
            reasons = [*reasons, "serve_seen"]
        elif found is not None:
            chance += 0.1
            reasons = [*reasons, "movement"]
        add("missed", index, video_id, lo, hi, chance, reasons, team, found)

    members = range(check.first, check.end)
    for k in members:
        item = items[k]
        after = items[k + 1] if k + 1 < check.end else None
        same_file = after is not None and after.video_id == item.video_id
        gap = after.start_s - item.end_s if same_file else 0.0
        roomy = gap >= ROOM * usual_s
        if item.winner is None and not item.manual:
            team = after.server if same_file and not roomy else None
            add("no_winner", k, item.video_id, item.start_s, item.end_s, 0.95, ["no_winner"], team)
        elif item.end_s - item.start_s >= max(25.0, 2.5 * rally_s):
            add("long", k, item.video_id, item.start_s, item.end_s, 0.2, ["long"])
        if after is None:
            continue
        # Whoever serves next won the last rally. If that was not the last found one, there was
        # another in between.
        # DE: Wer als Nächster aufschlägt, hat den letzten Ballwechsel gewonnen. War das nicht
        # der zuletzt gefundene, gab es dazwischen noch einen.
        against = after.server is not None and (
            (item.winner is not None and item.winner != after.server) or item.conflict
        )
        clue = (0.3, ["server"]) if against else (0.0, [])
        if same_file:
            if roomy or found_in(item.video_id, item.end_s, after.start_s):
                chance = (0.45 if gap >= 2.2 * usual_s else 0.25) + clue[0]
                pause(k + 1, item.video_id, item.end_s, after.start_s, chance,
                      [*(["pause"] if roomy else []), *clue[1]], after.server)  # fmt: skip
        else:
            # The match was cut into files here (DE: hier wurde das Spiel in Dateien geteilt).
            stop = lengths_s.get(item.video_id, item.end_s)
            for video_id, lo, hi in (
                (item.video_id, item.end_s, min(stop, item.end_s + EDGE_S)),
                (after.video_id, max(0.0, after.start_s - EDGE_S), after.start_s),
            ):
                if hi - lo >= usual_s / 2:
                    pause(k + 1, video_id, lo, hi, 0.25 + clue[0], ["files", *clue[1]],
                          after.server)  # fmt: skip
    if check.first == check.end:
        return out

    first, last = items[check.first], items[check.end - 1]
    before = items[check.first - 1] if check.first else None
    lo = max(0.0, first.start_s - EDGE_S)
    if before is not None and before.video_id == first.video_id:
        lo = max(lo, before.end_s)
    # Serves of the warm-up look the same (DE: Aufschläge beim Einspielen sehen gleich aus).
    pause(check.first, first.video_id, lo, first.start_s, 0.2, ["set_start"], first.server, 0.5)

    hi = min(lengths_s.get(last.video_id, last.end_s), last.end_s + EDGE_S)
    if check.end < len(items) and items[check.end].video_id == last.video_id:
        hi = min(hi, items[check.end].start_s)
    winner = score_service.set_is_won(check.real, check.set_no)
    if winner is not None and last.winner is not None and last.winner != winner:
        # The set cannot end with a point of the loser (DE: der Verlierer macht nie den Satzball).
        pause(check.end, last.video_id, last.end_s, hi, 0.7, ["last_point"], winner)
    elif winner is None or last.winner is None:
        pause(check.end, last.video_id, last.end_s, hi, 0.2, ["set_end"], winner, 0.5)
    return out


def _nearest_s(items: list[Item], k: int) -> float | None:
    """Seconds to the nearest other rally of the same video (DE: Sekunden zum nächsten)."""
    gaps = []
    if k > 0 and items[k - 1].video_id == items[k].video_id:
        gaps.append(items[k].start_s - items[k - 1].end_s)
    if k + 1 < len(items) and items[k + 1].video_id == items[k].video_id:
        gaps.append(items[k + 1].start_s - items[k].end_s)
    return min(gaps, default=None)


def _surplus_places(items: list[Item], check: SetCheck) -> list[Place]:
    out = []
    swapped = sum(check.missing) > 0
    too_many = sum(check.counted) > sum(check.real)
    for k in range(check.first, check.end):
        item = items[k]
        if item.winner is None or not check.surplus[item.winner]:
            continue
        if item.manual:
            # Rarely wrong, but a slip of the hand has to be found too.
            # DE: Selten falsch, aber auch ein Vertipper muss auffindbar sein.
            points = _points_before(items, check, k)
            out.append(
                Place("winner", check.set_no, k, item.video_id, item.start_s, item.end_s,
                      WORTH_ASKING, ["by_hand"], points, item.winner)
            )  # fmt: skip
            continue
        doubt = 1.0 - (item.confidence if item.confidence is not None else 0.5)
        reasons = ["server"] if item.conflict else ["unsure"]
        kind, chance = "winner", doubt if swapped else 0.0
        if too_many:
            near = _nearest_s(items, k)
            signs = [
                ("short", item.end_s - item.start_s < 4.0),
                ("no_touches", not item.touches),
                ("close", near is not None and near < 6.0),
            ]
            extra = 0.15 + 0.25 * sum(yes for _, yes in signs)
            if extra >= chance:
                kind, chance = "extra", extra
                reasons = [name for name, yes in signs if yes] or ["unsure"]
        out.append(
            Place(kind, check.set_no, k, item.video_id, item.start_s, item.end_s,
                  min(chance, 0.95), reasons, _points_before(items, check, k), item.winner)
        )  # fmt: skip
    return out


# ----------------------------------------------------------------------------------------
# With the database (DE: mit der Datenbank)
# ----------------------------------------------------------------------------------------


def _load_real(db: Session, user: User, event) -> list[tuple[int, int]]:
    """Entered score in the order of the event's teams (DE: in der Reihenfolge der Teams)."""
    row = db.get(Setting, (user.id, REAL_SCORE + event.id))
    if row is None:
        return []
    sets = [(int(a), int(b)) for a, b in row.value["sets"]]
    # The owner may have swapped team A and B since (DE: Teams können getauscht worden sein).
    if row.value["team_a_id"] == event.team_b_id != event.team_a_id:
        sets = [(b, a) for a, b in sets]
    return sets


def save_real(db: Session, user: User, event_id: str, sets: list[tuple[int, int]]) -> bool:
    """Store how the sets really ended; an empty list forgets it.

    DE: Echte Satzergebnisse speichern; eine leere Liste löscht sie.
    """
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return False
    if event.team_a_id is None or event.team_b_id is None:
        raise ValueError("the event needs two teams")
    if len(sets) > MAX_SETS or any(not 0 <= p <= MAX_POINTS for pair in sets for p in pair):
        raise ValueError("not a score")
    forget(db, user, event_id)
    if sets:
        value = {"team_a_id": event.team_a_id, "sets": [list(pair) for pair in sets]}
        db.add(Setting(owner_id=user.id, key=REAL_SCORE + event_id, value=value))
    db.commit()
    return True


def forget(db: Session, user: User, event_id: str) -> None:
    """Drop the entered score (no commit) (DE: eingegebenen Spielstand löschen)."""
    db.execute(
        delete(Setting).where(Setting.owner_id == user.id, Setting.key == REAL_SCORE + event_id)
    )


@dataclass
class _Loaded:
    score: dict
    videos: dict
    items: list[Item]
    missed: list[Missed]
    real: list[tuple[int, int]]


def _load(db: Session, user: User, storage: Storage, event_id: str) -> _Loaded | None:
    event = events_repo.get_event(db, user.id, event_id)
    score = score_service.event_score(db, user, event_id)
    if event is None or score is None:
        return None
    videos = {v.id: v for v in videos_repo.list_videos(db, user.id, event_id)}
    if event.team_a_id is None or event.team_b_id is None:
        return _Loaded(score, videos, [], [], [])
    teams = {score["team_a_id"]: 0, score["team_b_id"]: 1}
    plays = {video_id: plays_service.load(storage, v) for video_id, v in videos.items()}
    items = []
    before = None
    for rally in score["rallies"]:
        play = plays[rally["video_id"]].get(rally["id"])
        won = (play or {}).get("winner") or {}
        manual_server = rally["serving_source"] == "manual"
        server = rally["serving_team_id"] if manual_server else plays_service.serving_team(play)
        marked = rally["set_start"]
        # Started by a lineup entered for a new set (DE: durch eine neue Aufstellung begonnen).
        if marked is None and before and rally["set_no"] != before["set_no"]:
            marked = None if before["set_ended"] else True
        by_hand = rally["point_source"] == "manual"
        items.append(
            Item(
                id=rally["id"],
                video_id=rally["video_id"],
                start_s=rally["frame_start"] / rally["fps"],
                end_s=rally["frame_end"] / rally["fps"],
                winner=teams.get(rally["point_team_id"]),
                server=teams.get(server),
                manual=by_hand,
                confidence=won.get("confidence"),
                conflict=not by_hand
                and won.get("by") == "next_serve"
                and won.get("confidence", 1.0) < 0.5,
                touches=bool((play or {}).get("touches")),
                starts_set=marked,
            )
        )
        before = rally
    missed = []
    for video in videos.values():
        fps = video.fps or 25.0
        taken = [i for i in items if i.video_id == video.id]
        for entry in plays_service.load_missed(storage, video):
            start_s, end_s = entry["frame_start"] / fps, entry["frame_end"] / fps
            # Added by the owner since the last run (DE: inzwischen vom Besitzer angelegt).
            if any(start_s < i.end_s and i.start_s < end_s for i in taken):
                continue
            missed.append(Missed(video.id, start_s, end_s, teams.get(entry["serving_team_id"])))
    return _Loaded(score, videos, items, missed, _load_real(db, user, event))


def _set_starts(data: _Loaded, checks: list[SetCheck]) -> dict[str, bool]:
    """Set borders the counted score has elsewhere: rally id → a set starts there.

    DE: Satzgrenzen, die der gezählte Stand woanders hat: Ballwechsel-ID → Satzbeginn.
    """
    rallies = data.score["rallies"]
    wanted = {check.first for check in checks if check.end > check.first}
    last = max((check.end for check in checks), default=0)
    wanted.add(last)
    has = {
        k for k in range(len(rallies)) if k == 0 or rallies[k]["set_no"] != rallies[k - 1]["set_no"]
    }
    return {
        rallies[k]["id"]: k in wanted
        for k in range(1, min(last + 1, len(rallies)))
        if (k in wanted) != (k in has)
    }


def event_check(db: Session, user: User, storage: Storage, event_id: str) -> dict | None:
    """The real score beside the counted one, with places to look at.

    DE: Der echte Stand neben dem gezählten, mit Stellen zum Nachsehen.
    """
    data = _load(db, user, storage, event_id)
    if data is None:
        return None
    rallies, videos = data.score["rallies"], data.videos
    out = {
        "event_id": event_id,
        "team_a_id": data.score["team_a_id"],
        "team_b_id": data.score["team_b_id"],
        "needs_teams": None in (data.score["team_a_id"], data.score["team_b_id"]),
        "rallies": len(rallies),
        "real": [list(pair) for pair in data.real],
        "sets": [],
        "borders_differ": False,
        "set_starts": [],
    }
    if not data.real or not data.items:
        return out
    lengths = {v.id: v.duration_s for v in videos.values() if v.duration_s}
    checks = check_sets(data.items, data.real, data.missed, lengths)
    starts = _set_starts(data, checks)
    out["borders_differ"] = bool(starts)
    out["set_starts"] = [
        {"rally_no": no, "video_id": r["video_id"], "start_s": r["frame_start"] / r["fps"]}
        for no, r in enumerate(rallies, start=1)
        if starts.get(r["id"])
    ]
    out["sets"] = [
        {
            "set_no": check.set_no,
            "real": list(check.real),
            "counted": list(check.counted),
            "missing": list(check.missing),
            "surplus": list(check.surplus),
            "places": [_place_out(data, check, place) for place in check.places],
        }
        for check in checks
    ]
    return out


def _place_out(data: _Loaded, check: SetCheck, place: Place) -> dict:
    teams = (data.score["team_a_id"], data.score["team_b_id"])
    video = data.videos[place.video_id]
    fps = video.fps or 25.0
    item = data.items[place.index] if place.kind != "missed" else None
    found = place.found
    return {
        # Stable while the rallies around stay (DE: stabil, solange die Nachbarn bleiben).
        # The set too: one pause can be the end of a set and the start of the next.
        # DE: Auch der Satz: eine Pause kann Satzende und Anfang des nächsten sein.
        "id": f"{check.set_no}:{place.kind}:{place.video_id}:{round(place.start_s * fps)}",
        "kind": place.kind,
        "level": "high" if place.chance >= HIGH else "medium" if place.chance >= MEDIUM else "low",
        "reasons": place.reasons,
        "points_before": list(place.points),
        "video_id": place.video_id,
        "fps": fps,
        "media_deleted": video.media_deleted,
        "frame_start": round(place.start_s * fps),
        "frame_end": round(place.end_s * fps),
        "rally_id": item.id if item else None,
        # The rally itself, or the one before the pause; None at the start of the set.
        # DE: Der Ballwechsel selbst oder der vor der Pause; None am Satzanfang.
        "rally_no": place.index + 1
        if item
        else (place.index if place.index > check.first else None),
        "team_id": teams[place.team] if place.team is not None else None,
        "found": {"frame_start": round(found.start_s * fps), "frame_end": round(found.end_s * fps)}
        if found
        else None,
    }


def apply_set_starts(db: Session, user: User, storage: Storage, event_id: str) -> bool:
    """Move the set borders of the counted score to the ones found with the real score.

    DE: Satzgrenzen des gezählten Stands auf die mit dem echten Stand gefundenen setzen.
    """
    # A moved border can shift the ones the rules set after it, so look again until all fit.
    # DE: Eine verschobene Grenze kann die Regelgrenzen danach verschieben: erneut prüfen.
    for _ in range(2 * MAX_SETS):
        data = _load(db, user, storage, event_id)
        if data is None:
            return False
        if not data.real or not data.items:
            break
        starts = _set_starts(data, check_sets(data.items, data.real, data.missed, {}))
        if not starts:
            break
        for rally_id, begins in starts.items():
            rally = rallies_service.get_rally(db, user, rally_id)
            if rally is not None:
                rally.set_start = begins
        db.flush()
    db.commit()
    return True
