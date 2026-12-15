"""Match score from rally point winners (SPEC §5.8a).

The score is derived, never stored: every rally may carry the team that won it, and the
score, set number, serving team and rotation at any rally follow from the rallies in
video order. ``compute_score`` is pure; ``event_score`` loads an event's rallies.
DE: Spielstand aus den Punktgewinnern der Ballwechsel. Er wird nie gespeichert, sondern
aus den Ballwechseln in Videoreihenfolge abgeleitet; ``compute_score`` ist rein.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from volleytrack.core.storage import Storage
from volleytrack.db.models import Lineup, Rally, User
from volleytrack.db.repositories import events as events_repo
from volleytrack.db.repositories import videos as videos_repo
from volleytrack.services import rallies as rallies_service

SET_POINTS = 25
DECIDING_SET_POINTS = 15
DECIDING_SET_NO = 5
WIN_MARGIN = 2


@dataclass
class RallyInput:
    """What the score needs from one rally.

    DE: Was der Spielstand von einem Ballwechsel braucht.
    """

    id: str
    point_team_id: str | None = None
    serving_team_id: str | None = None
    serving_source: str | None = None
    set_start: bool | None = None
    # Lineup set-start marker (PR 20 lineups with from_frame > 0) right before this rally.
    # DE: Satzbeginn-Markierung einer Aufstellung direkt vor diesem Ballwechsel.
    lineup_set_start: bool = False


@dataclass
class RallyScore:
    """Score state around one rally; ``a``/``b`` follow the event's team A/B.

    DE: Spielstand rund um einen Ballwechsel; ``a``/``b`` wie Team A/B der Veranstaltung.
    """

    id: str
    set_no: int
    points_before: tuple[int, int]
    points_after: tuple[int, int]
    sets_before: tuple[int, int]
    sets_after: tuple[int, int]
    serving_team_id: str | None
    # 'manual', 'previous_point' (winner of the previous rally serves) or 'auto'.
    serving_source: str | None
    # Rotations since set start per team (0–5); 0 = starting lineup.
    # DE: Rotationen seit Satzbeginn je Team (0–5); 0 = Startaufstellung.
    rotation: tuple[int, int]
    set_ended: bool
    set_winner_team_id: str | None = None


@dataclass
class SetResult:
    set_no: int
    points: tuple[int, int]
    winner_team_id: str | None
    finished: bool


@dataclass
class ScoreResult:
    rallies: list[RallyScore] = field(default_factory=list)
    sets: list[SetResult] = field(default_factory=list)
    sets_won: tuple[int, int] = (0, 0)


def set_target(set_no: int) -> int:
    """Points needed to win set ``set_no`` (25, or 15 in the deciding 5th set).

    DE: Nötige Punkte für Satz ``set_no`` (25, im 5. Satz 15).
    """
    return DECIDING_SET_POINTS if set_no >= DECIDING_SET_NO else SET_POINTS


def set_is_won(points: tuple[int, int], set_no: int) -> int | None:
    """Index (0 = A, 1 = B) of the team that won the set at ``points``, else None.

    DE: Index des Teams, das den Satz bei ``points`` gewonnen hat, sonst None.
    """
    target = set_target(set_no)
    a, b = points
    if a >= target and a - b >= WIN_MARGIN:
        return 0
    if b >= target and b - a >= WIN_MARGIN:
        return 1
    return None


def compute_score(rallies: list[RallyInput], team_a_id: str, team_b_id: str) -> ScoreResult:
    """Walk the rallies in order and derive score, sets, server and rotation.

    Rules (indoor volleyball): rally-point scoring, sets to 25 (5th to 15) with a 2-point
    lead. A set ends by the rules after the rally that wins it; ``set_start`` overrides
    that (True = new set here, False = keep counting). The serving team is the manual one,
    else the winner of the previous rally in the set, else the auto-detected one. A team
    that wins a rally it did not serve rotates once (side-out). Rallies without a winner
    leave the score unchanged.
    DE: Ballwechsel der Reihe nach durchgehen; Regeln: Rally-Point, Sätze bis 25 (5. bis 15)
    mit 2 Punkten Vorsprung. ``set_start`` überschreibt die Satzgrenze. Aufschlag: manuell,
    sonst Gewinner des vorigen Ballwechsels, sonst automatisch erkannt. Wer bei
    gegnerischem Aufschlag punktet, rotiert einmal.
    """
    teams = (team_a_id, team_b_id)
    result = ScoreResult()
    set_no = 0
    points = (0, 0)
    sets = [0, 0]
    rotation = [0, 0]
    set_over = True
    last_set_winner: int | None = None
    previous_winner: str | None = None

    def close_set(finished: bool) -> None:
        if set_no == 0:
            return
        winner = set_is_won(points, set_no)
        result.sets.append(
            SetResult(
                set_no=set_no,
                points=points,
                winner_team_id=teams[winner] if winner is not None else None,
                finished=finished,
            )
        )

    for rally in rallies:
        forced = rally.set_start is True or (rally.lineup_set_start and rally.set_start is None)
        new_set = forced or (set_over and rally.set_start is not False)
        if new_set and not (set_no > 0 and points == (0, 0) and not set_over):
            close_set(finished=set_over)
            set_no += 1
            points = (0, 0)
            rotation = [0, 0]
            previous_winner = None
            last_set_winner = None
            set_over = False
        elif set_no == 0:
            set_no = 1
        if rally.set_start is False and set_over and set_no > 0:
            # The owner says the set went on: take back the set the rules gave.
            # DE: Der Satz ging laut Nutzer weiter: den nach Regeln vergebenen Satz zurücknehmen.
            if last_set_winner is not None:
                sets[last_set_winner] -= 1
                last_set_winner = None
            set_over = False

        if rally.serving_source == "manual" and rally.serving_team_id in teams:
            server, server_source = rally.serving_team_id, "manual"
        elif previous_winner is not None:
            server, server_source = previous_winner, "previous_point"
        elif rally.serving_team_id in teams:
            server, server_source = rally.serving_team_id, "auto"
        else:
            server, server_source = None, None

        before = points
        sets_before = (sets[0], sets[1])
        winner = rally.point_team_id if rally.point_team_id in teams else None
        set_winner: str | None = None
        ended = False
        if winner is not None:
            idx = teams.index(winner)
            points = (points[0] + 1, points[1]) if idx == 0 else (points[0], points[1] + 1)
            if server is not None and server != winner:
                rotation[idx] = (rotation[idx] + 1) % 6
            previous_winner = winner
            won = set_is_won(points, set_no)
            if won is not None and not set_over:
                sets[won] += 1
                last_set_winner = won
                set_winner = teams[won]
                set_over = True
                ended = True

        result.rallies.append(
            RallyScore(
                id=rally.id,
                set_no=set_no,
                points_before=before,
                points_after=points,
                sets_before=sets_before,
                sets_after=(sets[0], sets[1]),
                serving_team_id=server,
                serving_source=server_source,
                rotation=(rotation[0], rotation[1]),
                set_ended=ended,
                set_winner_team_id=set_winner,
            )
        )

    close_set(finished=set_over)
    result.sets_won = (sets[0], sets[1])
    return result


def zone_one_number(lineup_zones: dict, rotation: int) -> int | None:
    """Jersey number standing in zone 1 (the server) after ``rotation`` rotations.

    Rotation is clockwise: after one rotation the starting zone-2 player is in zone 1.
    DE: Rückennummer in Zone 1 (Aufschläger) nach ``rotation`` Rotationen (im Uhrzeigersinn).
    """
    number = lineup_zones.get(str(rotation % 6 + 1))
    return int(number) if number is not None else None


def event_score(
    db: Session, user: User, event_id: str, storage: Storage | None = None
) -> dict | None:
    """Score over all videos of an event, in video order, as JSON-ready dict.

    DE: Spielstand über alle Videos einer Veranstaltung in Videoreihenfolge.
    """
    event = events_repo.get_event(db, user.id, event_id)
    if event is None:
        return None
    videos = videos_repo.list_videos(db, user.id, event_id)
    base = {
        "event_id": event_id,
        "team_a_id": event.team_a_id,
        "team_b_id": event.team_b_id,
        "rallies": [],
        "sets": [],
        "sets_won": [0, 0],
    }
    if not videos:
        return base
    videos = sorted(videos, key=lambda v: (v.order_index, v.created_at))
    video_ids = [video.id for video in videos]
    by_video: dict[str, list[Rally]] = {vid: [] for vid in video_ids}
    for rally in db.scalars(
        select(Rally)
        .where(Rally.video_id.in_(video_ids), Rally.deleted.is_(False))
        .order_by(Rally.frame_start)
    ):
        by_video[rally.video_id].append(rally)
    lineups: dict[str, list[Lineup]] = {vid: [] for vid in video_ids}
    for lineup in db.scalars(
        select(Lineup)
        .where(Lineup.video_id.in_(video_ids), Lineup.owner_id == user.id)
        .order_by(Lineup.from_frame)
    ):
        lineups[lineup.video_id].append(lineup)

    # Ball hints (SPEC §5.8) ride along so the UI can show them next to the score.
    # DE: Ball-Hinweise werden mitgeliefert, damit die UI sie neben dem Spielstand zeigt.
    hints: dict[str, dict] = {}
    if storage is not None:
        for video in videos:
            hints.update(rallies_service.ball_hints(db, user, storage, video.id))

    ordered: list[tuple[Rally, object]] = []
    inputs: list[RallyInput] = []
    for video in videos:
        # A lineup saved "from now" (from_frame > 0) marks a set start for the next rally.
        # DE: Eine Aufstellung „ab jetzt“ (from_frame > 0) markiert einen Satzbeginn.
        marks = sorted({lu.from_frame for lu in lineups[video.id] if lu.from_frame > 0})
        previous_start = -1
        for rally in by_video[video.id]:
            marked = any(previous_start < m <= rally.frame_start for m in marks)
            previous_start = rally.frame_start
            ordered.append((rally, video))
            inputs.append(
                RallyInput(
                    id=rally.id,
                    point_team_id=rally.point_team_id,
                    serving_team_id=rally.serving_team_id,
                    serving_source=rally.serving_source,
                    set_start=rally.set_start,
                    lineup_set_start=marked,
                )
            )

    if event.team_a_id is None or event.team_b_id is None:
        # Without two teams there is no score; still list the rallies in order.
        # DE: Ohne zwei Teams kein Spielstand; Ballwechsel trotzdem in Reihenfolge listen.
        base["rallies"] = [
            {**_rally_base(rally, video, hints), "set_no": None} for rally, video in ordered
        ]
        base["needs_teams"] = True
        return base

    score = compute_score(inputs, event.team_a_id, event.team_b_id)
    teams = (event.team_a_id, event.team_b_id)
    rallies_out = []
    for (rally, video), state in zip(ordered, score.rallies, strict=True):
        server_number = None
        if state.serving_team_id is not None:
            team_lineup = _lineup_at(lineups[video.id], state.serving_team_id, rally.frame_start)
            if team_lineup is not None:
                rot = state.rotation[teams.index(state.serving_team_id)]
                server_number = zone_one_number(team_lineup.zones, rot)
        rallies_out.append(
            {
                **_rally_base(rally, video, hints),
                "set_no": state.set_no,
                "points_before": list(state.points_before),
                "points_after": list(state.points_after),
                "sets_before": list(state.sets_before),
                "sets_after": list(state.sets_after),
                "serving_team_id": state.serving_team_id,
                "serving_source": state.serving_source,
                "server_number": server_number,
                "rotation": list(state.rotation),
                "set_ended": state.set_ended,
                "set_winner_team_id": state.set_winner_team_id,
            }
        )
    base["rallies"] = rallies_out
    base["sets"] = [
        {
            "set_no": s.set_no,
            "points": list(s.points),
            "winner_team_id": s.winner_team_id,
            "finished": s.finished,
        }
        for s in score.sets
    ]
    base["sets_won"] = list(score.sets_won)
    return base


def _rally_base(rally: Rally, video, hints: dict[str, dict]) -> dict:
    return {
        "id": rally.id,
        "video_id": video.id,
        "video": video.original_filename,
        "fps": video.fps or 25.0,
        "frame_start": rally.frame_start,
        "frame_end": rally.frame_end,
        "source": rally.source,
        "point_team_id": rally.point_team_id,
        "point_source": rally.point_source,
        "set_start": rally.set_start,
        "serving_team_id": rally.serving_team_id,
        "serving_source": rally.serving_source,
        "ball": hints.get(rally.id),
    }


def _lineup_at(lineups: list[Lineup], team_id: str, frame: int) -> Lineup | None:
    """Latest lineup of ``team_id`` that starts at or before ``frame``.

    DE: Letzte Aufstellung von ``team_id``, die spätestens bei ``frame`` beginnt.
    """
    found = None
    for lineup in lineups:
        if lineup.team_id == team_id and lineup.from_frame <= frame:
            found = lineup
    return found
