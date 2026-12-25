"""The whole path on a drawn match: file → proxy → calibration → worker → numbers → export.

Every expected value comes from the drawing, not from an earlier run of the app.
DE: Der ganze Weg an einem gezeichneten Spiel. Jeder erwartete Wert stammt aus der Zeichnung,
nicht aus einem früheren Lauf der App.
"""

from __future__ import annotations

import io
import json
import re

import cv2
import numpy as np
import pytest
from app_driver import App, Footage
from openpyxl import load_workbook
from sqlalchemy import delete, func, select

from volleytrack.core.storage import LocalStorage
from volleytrack.cv import ball as ball_cv
from volleytrack.cv import drawn_match as sm
from volleytrack.db import session as db_session_module
from volleytrack.db.models import Base, Calibration, Job, User, Video
from volleytrack.services import jobs as jobs_service
from volleytrack.services import track_edits as track_edits_service
from volleytrack.worker import processor as processor_module

pytestmark = pytest.mark.e2e

VIDEOS = ("video1", "video2")


def enter_lineups(app: App) -> None:
    """What the owner adds by hand: set 2 starts with file 2, and who stands where.

    DE: Was der Besitzer von Hand ergänzt: Satz 2 beginnt mit Datei 2, und wer wo steht.
    """
    first = app.get(f"/videos/{app.ids['video2']}/rallies")[0]
    app.patch(f"/rallies/{first['id']}", set_start=True)
    for set_no, video in enumerate(VIDEOS, start=1):
        for team, zones in sm.LINEUPS[set_no].items():
            saved = app.post(
                f"/videos/{app.ids[video]}/lineups",
                team_id=app.ids[team],
                zones={str(zone): number for zone, number in zones.items()},
            )
            assert saved["applied"]["missing_zones"] == []
            assert len(saved["applied"]["slots"]) == 6
    app.work()


def players(app: App, **scope) -> dict[tuple[str | None, int | None], dict]:
    names = {app.ids["A"]: "A", app.ids["B"]: "B", None: None}
    stats = app.get(f"/events/{app.ids['event']}/stats", **scope)["players"].values()
    return {(names[p["team_id"]], p["number"]): p for p in stats}


def expect_distances(found: dict, truth: list[sm.Half], tolerance: float = 0.1) -> None:
    assert set(found) == set(truth[0].paths)
    for key, player in found.items():
        # The tracker needs a few frames to start; people stand still then.
        # DE: Der Tracker braucht ein paar Frames zum Start; da stehen alle still.
        expected = sum(half.distance_m(*key) for half in truth)
        assert player["distance_m"] == pytest.approx(expected, rel=tolerance), key


def test_rallies_are_the_ones_that_were_played(match: App, footage: Footage) -> None:
    for video, truth in zip(VIDEOS, footage.truth, strict=True):
        rallies = match.get(f"/videos/{match.ids[video]}/rallies")
        assert len(rallies) == len(truth.rallies)
        for rally, real in zip(rallies, truth.rallies, strict=True):
            # From the toss to just after the landing (DE: vom Aufwurf bis nach dem Aufprall).
            assert 0 <= real.serve_frame - rally["frame_start"] <= 1.2 * sm.FPS
            assert 0 <= rally["frame_end"] - real.landing_frame <= 1.0 * sm.FPS
            assert rally["serving_team_id"] == match.ids[real.server]
            assert rally["point_team_id"] == match.ids[real.winner]
            assert rally["ball"]["landing_x_m"] == pytest.approx(real.landing_m[0], abs=0.6)
            assert rally["ball"]["landing_y_m"] == pytest.approx(real.landing_m[1], abs=0.6)


def test_people_stand_where_they_were_drawn(match: App, footage: Footage) -> None:
    for video, truth in zip(VIDEOS, footage.truth, strict=True):
        real = np.stack(list(truth.paths.values()))
        url = f"/videos/{match.ids[video]}/positions"
        window = {"from_s": 10.0, "to_s": 25.0}
        frames = match.get(url, **window)["frames"]
        assert len(frames) > 14 * sm.FPS
        errors = []
        for frame, people in frames:
            # Referee and coach are not players (DE: Schiedsrichter und Trainer zählen nicht).
            assert len(people) <= 12
            for _track, x_m, y_m in people:
                errors.append(np.linalg.norm(real[:, frame] - (x_m, y_m), axis=1).min())
        assert np.median(errors) < 0.2
        # Partly hidden people on the far side are up to a metre off.
        # DE: Teils verdeckte Personen auf der fernen Seite liegen bis zu 1 m daneben.
        assert np.percentile(errors, 95) < 1.0
        overlay = f"/videos/{match.ids[video]}/overlay"
        for all_people, count in ((False, 12), (True, 14)):
            boxes = match.get(overlay, from_s=10.0, to_s=15.0, all_people=all_people)["frames"]
            assert max(len(people) for _, people in boxes) == count


def test_numbers_of_the_match(match: App, footage: Footage) -> None:
    enter_lineups(match)
    found = players(match)
    expect_distances(found, list(footage.truth))
    for player in found.values():
        assert player["videos"] == 2
        assert 1.8 < player["max_speed_mps"] < 6.0
        assert sum(player["zones_pct"].values()) == pytest.approx(1.0, abs=0.05)

    # One set and one rally count only their own part of the video.
    # DE: Ein Satz und ein Ballwechsel zählen nur ihren Teil des Videos.
    first, second = footage.truth
    one_set = players(match, set_no=2)
    rallies = match.get(f"/events/{match.ids['event']}/score")["rallies"]
    for key, player in one_set.items():
        span = rallies[3]["frame_start"], rallies[4]["frame_end"]
        assert player["distance_m"] == pytest.approx(second.distance_m(*key, *span), rel=0.12)
    in_rally = players(match, rally_id=rallies[1]["id"])
    for key, player in in_rally.items():
        span = rallies[1]["frame_start"], rallies[1]["frame_end"]
        assert player["distance_m"] == pytest.approx(first.distance_m(*key, *span), rel=0.12)

    # The teams changed halves between the files, yet a heatmap stays on one.
    # DE: Die Teams tauschten die Hälften, eine Heatmap bleibt trotzdem auf einer.
    for number, half in ((sm.LINEUPS[1]["A"][6], 0), (sm.LINEUPS[1]["B"][6], 1)):
        team = "A" if half == 0 else "B"
        key = found[(team, number)]["key"]
        grid = np.array(match.get(f"/events/{match.ids['event']}/heatmap", key=key)["heatmap"])
        middle = grid.shape[0] // 2
        halves = grid[:middle].sum(), grid[middle:].sum()
        assert halves[half] > 50 * halves[1 - half]


def test_score_servers_and_rotations(match: App) -> None:
    enter_lineups(match)
    score = match.get(f"/events/{match.ids['event']}/score")
    assert [s["points"] for s in score["sets"]] == [[2, 1], [1, 1]]
    # Set 1: 7 serves twice, then B has rotated once, so its zone 2 (8) serves.
    # DE: Satz 1: 7 schlägt zweimal auf, dann hat B rotiert, also schlägt Zone 2 (8) auf.
    assert [r["server_number"] for r in score["rallies"]] == [7, 7, 8, 10, 10]
    tables = {t["team_id"]: t for t in score["rotations"]}
    assert all(t["total"] is not None for t in tables.values())
    won = {team: sum(r["won"] for r in tables[match.ids[team]]["total"]) for team in "AB"}
    assert won == {"A": 3, "B": 2}


def test_excel_and_comparison(match: App, footage: Footage) -> None:
    enter_lineups(match)
    event = match.ids["event"]
    book = load_workbook(io.BytesIO(match.get(f"/events/{event}/export.xlsx").content))
    assert book.sheetnames == ["Подія", "Гравці", "Розіграші", "Розстановка", "Сети",
                               "Ефективність", "Дії", "Довідка"]  # fmt: skip
    assert book["Гравці"].max_row == 1 + 12
    assert [row[8] for row in book["Розіграші"].iter_rows(min_row=2, values_only=True)] == [
        "1:0", "1:1", "2:1", "0:1", "1:1",
    ]  # fmt: skip
    assert book["Сети"].max_row == 1 + 2 * 12
    # When a rally starts, everybody is in the zone of the lineup.
    # DE: Bei Beginn eines Ballwechsels steht jeder in der Zone der Aufstellung.
    formation = list(book["Розстановка"].iter_rows(min_row=2, values_only=True))
    for team in "AB":
        zones = {row[2]: row[3] for row in formation if row[0] == 1 and row[1].endswith(team)}
        assert zones == {f"№{number}": zone for zone, number in sm.LINEUPS[1][team].items()}

    compared = match.get("/compare", event_ids=[event], team_id=match.ids["A"])
    assert {p["number"] for p in compared["players"]} == set(sm.LINEUPS[1]["A"].values())


def test_corrections_and_undo(match: App, footage: Footage) -> None:
    enter_lineups(match)
    video, truth = match.ids["video1"], footage.truth[0]
    before = players(match)
    track = next(
        t for t in match.get(f"/videos/{video}/tracks")
        if t["number"] == 7 and t["team_id"] == match.ids["A"]
    )  # fmt: skip
    cut = truth.rallies[1].serve_frame - 100
    edits = f"/videos/{video}/track-edits"

    # A substitution: from the second rally on it is number 99.
    # DE: Eine Auswechslung: ab dem zweiten Ballwechsel ist es die Nummer 99.
    split = match.post(edits, op="split", payload={"track_no": track["track_no"], "frame_idx": cut})
    new_no = split["payload"]["new_track_no"]
    number = {"track_no": new_no, "team_id": match.ids["A"], "number": 99}
    match.post(edits, op="assign", payload=number)
    match.work()
    after = players(match)
    assert set(after) == set(before) | {("A", 99)}
    assert after[("A", 99)]["distance_m"] == pytest.approx(truth.distance_m("A", 7, cut), rel=0.12)
    assert after[("A", 7)]["distance_m"] + after[("A", 99)]["distance_m"] == pytest.approx(
        before[("A", 7)]["distance_m"], rel=0.03
    )
    assert after[("B", 8)]["distance_m"] == pytest.approx(before[("B", 8)]["distance_m"], rel=0.01)

    match.post(f"{edits}/undo-last")
    match.post(f"{edits}/undo-last")
    match.work()
    undone = players(match)
    assert set(undone) == set(before)
    for key, player in undone.items():
        assert player["distance_m"] == pytest.approx(before[key]["distance_m"], rel=0.001), key


class OtherOrder(sm.PixelDetector):
    """Finds the same people in another order, so the tracker numbers them differently."""

    kinds = ("staff", "B", "A")


def test_a_correction_gives_the_numbers_of_a_full_run(match: App) -> None:
    """Kept results change nothing: without them the same comes out, only later.

    DE: Aufgehobene Ergebnisse ändern nichts: ohne sie kommt dasselbe heraus, nur später.
    """
    video = match.ids["video1"]
    folder = next(p.parent for p in match.data_dir.rglob("tracks_raw.parquet") if video in str(p))
    kept = ("kept_jumps.json.gz", "kept_stats.json.gz")

    def results() -> dict:
        names = ("stats.json", "touches.json", "ball_hints.json", "serves.json", "jumps.json")
        return {name: json.loads((folder / name).read_text()) for name in names}

    def expect_same_as_a_full_run() -> None:
        quick = results()
        for name in kept:
            (folder / name).unlink()
        with db_session_module.get_session_factory()() as db:
            user = db.scalar(select(User))
            track_edits_service.enqueue_refresh(db, user, video_id=video)
        match.work()
        assert results() == quick

    rallies = match.get(f"/videos/{video}/rallies")
    tracks = match.get(f"/videos/{video}/tracks")
    player = max((t for t in tracks if t["team_id"]), key=lambda t: t["frame_to"] - t["frame_from"])
    cut = rallies[1]["frame_start"] - 50
    payload = {"track_no": player["track_no"], "frame_idx": cut}
    match.post(f"/videos/{video}/track-edits", op="split", payload=payload)
    match.work()
    expect_same_as_a_full_run()

    # A rally the program missed: its actions appear without processing the video again.
    # DE: Ein übersehener Ballwechsel: seine Aktionen kommen ohne neue Verarbeitung.
    missed = rallies[1]
    match.call("DELETE", f"/rallies/{missed['id']}")
    match.work()
    assert missed["id"] not in results()["touches.json"]
    # Found again, the others are still the same rows (DE: die anderen bleiben dieselben).
    left = [r["id"] for r in match.get(f"/videos/{video}/rallies")]
    assert left == [r["id"] for r in rallies if r is not missed]
    span = {key: missed[key] for key in ("frame_start", "frame_end")}
    added = match.post(f"/videos/{video}/rallies", **span)
    match.work()
    assert len(results()["touches.json"][added["id"]]["touches"]) >= 3
    expect_same_as_a_full_run()


def test_processing_again_keeps_the_owners_work(match: App, footage: Footage, monkeypatch) -> None:
    enter_lineups(match)
    video = match.ids["video1"]
    rally = match.get(f"/videos/{video}/rallies")[1]
    match.patch(f"/rallies/{rally['id']}", point_team_id=match.ids["A"])  # the owner's word
    monkeypatch.setattr(processor_module, "UltralyticsDetector", OtherOrder)
    match.post(f"/videos/{video}/process", preset="accurate")
    match.work()
    stages = [j["stage"] for j in match.get("/jobs") if j["kind"] == "track"]
    assert stages[-1] == "14 tracks, 12/12 edits kept"
    expect_distances(players(match), list(footage.truth))
    score = match.get(f"/events/{match.ids['event']}/score")
    assert [s["points"] for s in score["sets"]] == [[3, 0], [1, 1]]


def tag_first_set(app: App, footage: Footage) -> None:
    """Every rally of file 1 as its server and winner played it: serve, then attack or ace.

    DE: Jeder Ballwechsel von Datei 1: Aufschlag, dann Angriff, oder gleich ein Ass.
    """
    video = app.ids["video1"]
    for i, real in enumerate(footage.truth[0].rallies):
        # The first point is an ace; the key is pressed up to 2 s after the landing.
        # DE: Der erste Punkt ist ein Ass; die Taste kommt bis zu 2 s nach dem Aufprall.
        after = real.landing_frame + 2 * sm.FPS
        moments = (
            [("ace", real.server, after)]
            if i == 0
            else [("serve", real.server, real.serve_frame), ("attack", real.winner, after)]
        )
        for kind, team, frame in moments:
            number = 7 if team == "A" else 8
            body = {"kind": kind, "team_id": app.ids[team], "number": number}
            app.post(f"/videos/{video}/actions", frame_idx=int(frame), **body)


def test_tagged_actions(match: App, footage: Footage, monkeypatch) -> None:
    enter_lineups(match)
    tag_first_set(match, footage)
    event, video = match.ids["event"], match.ids["video1"]
    names = {match.ids["A"]: "A", match.ids["B"]: "B"}

    def counts(**scope) -> dict:
        found = match.get(f"/events/{event}/actions", **scope)
        assert found["unknown_points"] == 0
        return {(names[p["team_id"]], p["number"]): p for p in found["players"]}

    truth = footage.truth[0].rallies
    before = counts()
    for team, number in (("A", 7), ("B", 8)):
        player = before[(team, number)]
        won = [i for i, r in enumerate(truth) if r.winner == team]
        assert player["serves"] == sum(r.server == team for r in truth)
        assert player["points"] == len(won)
        assert player["attack_points"] == player["attacks"] == len([i for i in won if i > 0])
    assert before[("A", 7)]["aces"] == 1
    first_set = counts(set_no=1)
    serves = sum(p["serves"] for p in first_set.values())
    assert serves == len(truth)
    # Nothing was tagged in set 2, the program found these (DE: in Satz 2 nur Funde).
    second_set = counts(set_no=2)
    assert sum(p["serves"] for p in second_set.values()) == len(footage.truth[1].rallies)
    assert sum(p["points"] for p in before.values()) == sum(
        p["points"] for part in (first_set, second_set) for p in part.values()
    )
    second = match.get(f"/videos/{video}/rallies")[1]
    assert sum(p["serves"] for p in counts(rally_id=second["id"]).values()) == 1
    book = load_workbook(io.BytesIO(match.get(f"/events/{event}/export.xlsx").content))
    assert book["Дії"].max_row == 1 + len(before)
    # Rotations, heatmaps and tags of a real match still fit on two pages.
    # DE: Rotationen, Heatmaps und Markierungen eines echten Spiels passen auf zwei Seiten.
    paper = match.get(f"/events/{event}/report.pdf").content
    assert re.search(rb"/Count (\d+)", paper).group(1) == b"2"

    # The owner's tags stay through corrections and a new processing with other tracks.
    # DE: Die Markierungen überstehen Korrekturen und eine neue Verarbeitung.
    def tagged() -> list[dict]:
        found = match.get(f"/videos/{video}/actions")
        # A new processing gives the rallies new ids and finds the ball's places anew.
        # DE: Neue Verarbeitung: neue IDs der Ballwechsel, Orte des Balls neu gefunden.
        derived = ("rally_id", "x_m", "y_m", "z_m", "speed_mps", "side")
        return [a | dict.fromkeys(derived) for a in found if a["source"] == "manual"]

    tags = tagged()
    for track in match.get(f"/videos/{video}/tracks")[:3]:
        edit = {"op": "delete", "payload": {"track_no": track["track_no"]}}
        match.post(f"/videos/{video}/track-edits", **edit)
    monkeypatch.setattr(processor_module, "UltralyticsDetector", OtherOrder)
    match.post(f"/videos/{video}/process", preset="accurate")
    match.work()
    assert tagged() == tags
    after = counts()
    for player in (("A", 7), ("B", 8)):
        for key in ("serves", "aces", "attack_points", "points"):
            assert after[player][key] == before[player][key]


def test_the_program_finds_the_actions(match: App, footage: Footage) -> None:
    """Every rally as it was drawn: serve, reception, set, attack … by the right team.

    DE: Jeder Ballwechsel wie gezeichnet: Aufschlag, Annahme, Zuspiel, Angriff … je Team.
    """
    good = total = 0
    for video, truth in zip(VIDEOS, footage.truth, strict=True):
        found = match.get(f"/videos/{match.ids[video]}/actions")
        for real in truth.rallies:
            for k, (frame, team) in enumerate(real.touches):
                kinds = ("set", "attack|tip", "reception|dig")[(k - 2) % 3] if k else "serve|ace"
                total += 1
                good += any(
                    abs(a["frame_idx"] - frame) <= 4
                    and a["team_id"] == match.ids[team]
                    and a["kind"] in kinds.split("|")
                    for a in found
                )
    # Drawn figures have no arms and hide each other (DE: Figuren ohne Arme, teils verdeckt).
    assert good >= 0.7 * total


def test_attack_map_and_reception_quality(match: App, footage: Footage) -> None:
    """Attacks are drawn 2 m from the left line, 1 m off the net, and passes come to (5.2, 7.9).

    DE: Angriffe sind 2 m neben der linken Linie und 1 m vor dem Netz gezeichnet, Pässe kommen
    nach (5,2; 7,9).
    """
    found = match.get(f"/events/{match.ids['event']}/shots")
    attacks = [s for s in found["shots"] if s["kind"] in ("attack", "tip") and s["from"]]
    assert len(attacks) >= 5
    starts = np.array([(s["from"]["x_m"], s["from"]["y_m"]) for s in attacks])
    # Across the court the picture is exact, along it much less (DE: längs ungenauer als quer).
    assert np.median(starts[:, 0]) == pytest.approx(2.0, abs=0.3)
    assert np.median(starts[:, 1]) == pytest.approx(8.0, abs=1.0)
    # The point falls 4.4 m in front of the end line, at x = 5.5 seen from that side.
    # DE: Der Punkt fällt 4,4 m vor der Grundlinie, x = 5,5 von dort gesehen.
    won = [s for s in attacks if s["result"] == "point"]
    assert len(won) == 4
    for attack in won:
        assert attack["to"]["x_m"] == pytest.approx(9 - 5.5, abs=0.8)
        assert attack["to"]["y_m"] == pytest.approx(18 - 4.4, abs=0.8)
        assert attack["zone"] == 6
    serves = [s for s in found["shots"] if s["kind"] in ("serve", "ace") and s["from"]]
    assert serves and all(s["from"]["y_m"] <= 0 for s in serves)
    rated = [r["quality"] for r in found["receptions"] if r["quality"] is not None]
    assert len(rated) >= 3
    assert rated.count(3) >= 0.7 * len(rated)

    # Every rally is drawn as serve, reception, set, attack, dig, set, attack …
    # DE: Jeder Ballwechsel ist als Aufschlag, Annahme, Pass, Angriff, Abwehr … gezeichnet.
    phases: dict[str, list[str | None]] = {}
    for attack in sorted(attacks, key=lambda s: s["t_s"]):
        phases.setdefault(attack["rally_id"], []).append(attack["phase"])
    firsts = [mine[0] for mine in phases.values()]
    later = [phase for mine in phases.values() for phase in mine[1:]]
    assert firsts.count("reception") >= 0.7 * len(firsts)
    assert later and set(later) == {"counter"}
    assert sum(s["setter"] is not None for s in attacks) >= 0.7 * len(attacks)

    # The same shots, once per team, on the scouting pages.
    # DE: Dieselben Schläge, je Team, auf den Seiten zur Gegneranalyse.
    event = match.get(f"/events/{match.ids['event']}")
    seen = []
    for team_id in (event["team_a_id"], event["team_b_id"]):
        scouted = match.get(f"/teams/{team_id}/scout")
        mine = next(e for e in scouted["events"] if e["event_id"] == event["id"])
        assert {s["team_id"] for s in mine["shots"]} <= {team_id}
        seen += [s["id"] for s in mine["shots"]]
    assert sorted(seen) == sorted(s["id"] for s in found["shots"])


def test_holes_in_the_defence(match: App, footage: Footage) -> None:
    """Where the ball came down and how far the closest player was, against the drawing.

    DE: Wo der Ball aufkam und wie weit der nächste Spieler weg war, verglichen mit der Zeichnung.
    """
    found = match.get(f"/events/{match.ids['event']}/defence")
    videos = [match.ids["video1"], match.ids["video2"]]
    drawn = []
    for video, half in zip(videos, footage.truth, strict=True):
        for rally in half.rallies:
            x, y = rally.landing_m
            if not (0 <= x <= 9 and 0 <= y <= 18):
                continue
            loser = "B" if rally.winner == "A" else "A"
            away = min(
                np.hypot(*(path[rally.landing_frame] - (x, y)))
                for (team, _), path in half.paths.items()
                if team == loser
            )
            at = (x, y) if y < 9 else (9 - x, 18 - y)
            drawn.append((video, rally.landing_frame / sm.FPS, match.ids[loser], at, away))
    assert len(drawn) >= 4
    good = 0
    for video, t_s, team_id, at, away in drawn:
        fall = next(
            (
                f for f in found["falls"]
                if f["video_id"] == video and abs(f["t_s"] - t_s) < 0.5 and f["team_id"] == team_id
            ),
            None,
        )  # fmt: skip
        if fall is None:
            continue
        assert np.hypot(fall["at"]["x_m"] - at[0], fall["at"]["y_m"] - at[1]) < 1.0
        # A drawn figure at the net may pass for a block, but nobody dug these balls.
        # DE: Eine Figur am Netz kann als Block gelten, abgewehrt hat diese Bälle niemand.
        assert fall["how"] in ("untouched", "block")
        assert len(fall["players"]) >= 5
        assert fall["players"][0]["away_m"] == pytest.approx(away, abs=1.0)
        good += 1
    assert good >= 0.8 * len(drawn)
    assert len(found["falls"]) <= len(drawn)
    assert found["held"]


def test_power_cut_during_detection(match: App, monkeypatch) -> None:
    video = match.ids["video1"]
    before = match.get(f"/videos/{video}/tracks")
    calls = 0

    class DiesOnce(sm.PixelDetector):
        def detect(self, frames):
            nonlocal calls
            calls += 1
            if calls == 270:  # past the first checkpoint (1000 frames)
                raise SystemExit("power cut")
            return super().detect(frames)

    monkeypatch.setattr(processor_module, "UltralyticsDetector", DiesOnce)
    match.post(f"/videos/{video}/process", preset="balanced")
    with pytest.raises(SystemExit):
        match.work()
    match.work()  # the worker starts again (DE: der Worker startet neu)
    stage = next(
        j["stage"] for j in reversed(match.get("/jobs"))
        if j["kind"] == "detect" and j["video_id"] == video
    )  # fmt: skip
    assert "1000 resumed" in stage
    keys = ("track_no", "frame_from", "frame_to", "team_id")
    after = match.get(f"/videos/{video}/tracks")
    assert [[t[k] for k in keys] for t in after] == [[t[k] for k in keys] for t in before]


def test_clicked_players_get_their_numbers(match: App, footage: Footage) -> None:
    video, truth = match.ids["video1"], footage.truth[0]
    clicks = []
    for (_team, number), path in truth.paths.items():
        x_px, y_px, _ = sm.STAND.project(*path[20])
        clicks.append({"x_px": x_px, "y_px": y_px, "number": number})
    saved = match.put(f"/videos/{video}/anchors/20", anchors=clicks)
    assert {(a["team_id"], a["number"]) for a in saved} == {
        (match.ids[team], number) for team, number in truth.paths
    }
    match.work()
    tracks = match.get(f"/videos/{video}/tracks")
    assert {(t["team_id"], t["number"]) for t in tracks if t["number"]} == {
        (match.ids[team], number) for team, number in truth.paths
    }


def _read(path) -> list[np.ndarray]:
    capture, frames = cv2.VideoCapture(str(path)), []
    while True:
        ok, frame = capture.read()
        if not ok:
            capture.release()
            return frames
        frames.append(frame)


def test_video_of_one_rally(match: App, tmp_path) -> None:
    video = match.ids["video1"]
    rally = match.get(f"/videos/{video}/rallies")[0]
    job = match.post(
        f"/videos/{video}/exports",
        rally_id=rally["id"], overlay="both", minimap=True, resolution="480",
    )  # fmt: skip
    match.work()
    out = tmp_path / "rally.mp4"
    out.write_bytes(match.get(f"/exports/{job['id']}/download").content)
    frames = _read(out)
    assert len(frames) == rally["frame_end"] - rally["frame_start"] + 1
    assert frames[0].shape[0] == 480
    proxy = _read(next(match.data_dir.rglob(f"{video}/proxy.mp4")))
    plain = cv2.resize(proxy[rally["frame_start"]], frames[0].shape[1::-1])
    changed = np.abs(frames[0].astype(int) - plain).max(axis=2) > 60
    assert 0.01 < changed.mean() < 0.4  # boxes and map, but the match is still there


def test_selected_rallies_of_both_files_in_one_video(match: App, tmp_path) -> None:
    """Notes pick two rallies; the drawing shows whether the right moments are in the video.

    DE: Notizen wählen zwei Ballwechsel; die Zeichnung zeigt, ob die Momente stimmen.
    """
    rallies = match.get(f"/events/{match.ids['event']}/score")["rallies"]
    chosen = [rallies[1], rallies[3]]
    for rally in chosen:
        frame = rally["frame_end"] + sm.FPS
        match.post(f"/videos/{rally['video_id']}/notes", frame_idx=frame, text="Ще раз")
    notes = match.get(f"/events/{match.ids['event']}/notes")
    assert [n["rally_no"] for n in notes] == [2, 4]
    reel = match.post(
        f"/events/{match.ids['event']}/reels", note_ids=[n["id"] for n in notes], resolution="480"
    )
    match.work()
    out = tmp_path / "reel.mp4"
    out.write_bytes(match.get(f"/exports/{reel['id']}/download").content)
    frames = _read(out)
    lengths = [r["frame_end"] - r["frame_start"] + 3 * sm.FPS for r in chosen]
    assert len(frames) == sum(lengths)
    for rally, at in zip(chosen, (0, lengths[0]), strict=True):
        proxy = _read(next(match.data_dir.rglob(f"{rally['video_id']}/proxy.mp4")))
        for step in (0, 2 * sm.FPS):
            shown = frames[at + step]
            real = cv2.resize(proxy[rally["frame_start"] - sm.FPS + step], shown.shape[1::-1])
            changed = np.abs(shown.astype(int) - real).max(axis=2) > 60
            half = shown.shape[0] // 2
            assert changed[:half].mean() < 0.005  # the same moment (DE: derselbe Moment)
            assert changed[half:].any()  # the caption (DE: die Beschriftung)
    # An export of the match list does not show it (DE: steht nicht bei den Exporten).
    assert match.get(f"/videos/{rallies[1]['video_id']}/exports") == []


def test_media_deleted_numbers_stay(match: App) -> None:
    enter_lineups(match)
    before = players(match)
    for video in VIDEOS:
        match.call("DELETE", f"/videos/{match.ids[video]}/media")
    assert list(match.data_dir.rglob("*.mp4")) == []
    assert players(match) == before
    match.call("GET", f"/videos/{match.ids['video1']}/stream", status=404)
    match.get(f"/events/{match.ids['event']}/export.xlsx")


@pytest.mark.parametrize("near_known", [True, False])
def test_corrections_without_the_video(match: App, footage: Footage, near_known: bool) -> None:
    enter_lineups(match)
    video, truth = match.ids["video1"], footage.truth[0]
    before = players(match)
    match.call("DELETE", f"/videos/{video}/media")
    with db_session_module.get_session_factory()() as db:
        row = db.get(Video, video)
        # As left behind by an older version, which kept these results under other names.
        # DE: Wie von einer älteren Version, die diese Ergebnisse unter anderen Namen ablegte.
        (match.data_dir / row.storage_dir / "postprocess_cache.json").unlink()
        if not near_known:
            db.scalar(
                select(Calibration).where(Calibration.video_id == video)
            ).near_side_team_id = None
            db.commit()
    tracks = match.get(f"/videos/{video}/tracks")
    teams = {t["track_no"]: t["team_id"] for t in tracks}
    track = next(t for t in tracks if t["number"] == 7 and t["team_id"] == match.ids["A"])
    cut = {"track_no": track["track_no"], "frame_idx": truth.rallies[1].serve_frame - 100}
    split = match.post(f"/videos/{video}/track-edits", op="split", payload=cut)
    match.work()
    after = {t["track_no"]: t["team_id"] for t in match.get(f"/videos/{video}/tracks")}
    assert after == {**teams, split["payload"]["new_track_no"]: match.ids["A"]}
    match.post(f"/videos/{video}/track-edits/undo-last")
    match.work()
    for key, player in players(match).items():
        assert player["distance_m"] == pytest.approx(before[key]["distance_m"], rel=0.001), key


def test_cancelled_ball_search_keeps_the_ball(match: App, monkeypatch) -> None:
    video = match.ids["video1"]
    score = f"/events/{match.ids['event']}/score"
    points = [r["point_team_id"] for r in match.get(score)["rallies"]]
    assert all(points)
    seen = 0

    class Dies(sm.PixelBallDetector):
        def detect(self, frames):
            nonlocal seen
            seen += len(frames)
            if seen >= 1040:
                raise SystemExit("power cut")
            return super().detect(frames)

    monkeypatch.setattr(ball_cv, "make_ball_detector", Dies)
    match.post(f"/videos/{video}/ball", preset="balanced")
    with pytest.raises(SystemExit):
        match.work()
    job = next(j for j in match.get("/jobs") if j["kind"] == "ball" and j["status"] == "running")
    match.post(f"/jobs/{job['id']}/cancel")
    with db_session_module.get_session_factory()() as db:
        db.execute(delete(Job).where(Job.status != "done"))
        db.commit()
    track = match.get(f"/videos/{video}/tracks")[0]
    edit = {"op": "delete", "payload": {"track_no": track["track_no"]}}
    match.post(f"/videos/{video}/track-edits", **edit)
    match.work()
    assert [r["point_team_id"] for r in match.get(score)["rallies"]] == points


def test_deleted_event_leaves_nothing(match: App, footage: Footage) -> None:
    enter_lineups(match)
    tag_first_set(match, footage)
    match.post(f"/videos/{match.ids['video1']}/notes", frame_idx=5, text="нотатка")
    match.call("DELETE", f"/events/{match.ids['event']}")
    for team in "AB":
        match.call("DELETE", f"/teams/{match.ids[team]}")
    with db_session_module.get_session_factory()() as db:
        rows = {
            table.name: db.scalar(select(func.count()).select_from(table))
            for table in Base.metadata.sorted_tables
        }
    assert {name: count for name, count in rows.items() if count} == {"users": 1}
    assert [p for p in (match.data_dir / "users").rglob("*") if p.is_file()] == []


def test_eco_preset_on_a_low_camera(empty_app: App, tmp_path) -> None:
    """The shared pass: play is found first, the ball is searched only there.

    DE: Der gemeinsame Lauf: zuerst wird das Spiel gefunden, der Ball nur dort gesucht.
    """
    app, truth = empty_app, sm.second_set()
    path = sm.write_video(truth, tmp_path / "low.mp4", sm.TRIPOD)
    teams = {name: app.post("/teams", name=name, color_primary=sm.HEX[name])["id"] for name in "AB"}
    event = app.post("/events", title="Eco", team_a_id=teams["A"], team_b_id=teams["B"])["id"]
    video = app.upload(event, path)
    app.work()
    app.calibrate(video, teams[truth.near], sm.TRIPOD)
    app.post(f"/videos/{video}/process", preset="eco")
    app.work()
    rallies = app.get(f"/videos/{video}/rallies")
    assert len(rallies) == len(truth.rallies)
    for rally, real in zip(rallies, truth.rallies, strict=True):
        assert rally["frame_start"] <= real.serve_frame + sm.FPS
        assert abs(rally["frame_end"] - real.landing_frame) <= 3 * sm.FPS
        assert rally["ball"] is not None
    stage = next(j["stage"] for j in app.get("/jobs") if j["kind"] == "detect")
    # "417 frames @ …; play 63%, PyTorch": fewer than every second frame.
    # DE: Weniger als jeder zweite Frame.
    assert int(stage.split()[0]) < 0.45 * truth.frames
    assert "play " in stage


def test_training_without_teams(empty_app: App, footage: Footage) -> None:
    app = empty_app
    event = app.post("/events", title="Тренування", kind="training")["id"]
    video = app.upload(event, footage.paths[1])
    app.work()
    app.calibrate(video, None)
    app.post(f"/videos/{video}/process", preset="fast")
    app.work()
    stats = app.get(f"/events/{event}/stats")
    assert stats["rallies"] == []  # drills are not rallies (DE: Übungen sind keine Ballwechsel)
    # Half of the frames lose somebody now and then: extra unnamed tracks are fine.
    # DE: Mit halb so vielen Frames geht mal jemand verloren: weitere Tracks sind in Ordnung.
    slots = {f"{side}{n}" for side in "AB" for n in range(1, 7)}
    assert slots <= {p["label"] for p in stats["players"].values()}


def test_whole_match_from_one_calibration(empty_app: App, footage: Footage) -> None:
    """Two files, one calibrated: the check offers it for the other, one start does both."""
    app = empty_app
    teams = {
        name: app.post("/teams", name=f"Команда {name}", color_primary=sm.HEX[name])["id"]
        for name in ("A", "B")
    }
    event = app.post("/events", title="E", team_a_id=teams["A"], team_b_id=teams["B"])["id"]
    videos = [app.upload(event, path) for path in footage.paths]
    app.work()
    app.calibrate(videos[0], teams[footage.truth[0].near])

    checked = app.get(f"/events/{event}/preflight")["videos"]
    assert [(v["reason"], v["warnings"]) for v in checked] == [(None, [])] * 2
    source = checked[1]["calibration"]
    assert source["video_id"] == videos[0]
    # The teams changed sides between the files, which only the owner knows.
    # DE: Zwischen den Dateien wurden die Seiten getauscht, das weiß nur der Besitzer.
    copied = {
        "video_id": source["video_id"],
        "frame_idx": source["frame_idx"],
        "near_side_team_id": teams[footage.truth[1].near],
    }
    items = [{"video_id": videos[0]}, {"video_id": videos[1], "calibration": copied}]
    assert app.post(f"/events/{event}/process", preset="balanced", videos=items) == {"queued": 2}
    app.work()

    assert [v["status"] for v in app.get(f"/events/{event}/videos")] == ["processed"] * 2
    for video, truth in zip(videos, footage.truth, strict=True):
        assert len(app.get(f"/videos/{video}/rallies")) == len(truth.rallies)


def test_lost_rally_is_found_by_the_real_score(match: App, footage: Footage, monkeypatch) -> None:
    """The search misses the last rally of file 1; the entered score and the ball give it back.

    DE: Die Suche übersieht den letzten Ballwechsel von Datei 1; Spielstand und Ball bringen
    ihn zurück.
    """
    real = footage.truth[0].rallies[-1]
    search = processor_module.detect_rallies
    monkeypatch.setattr(processor_module, "detect_rallies", lambda *a, **kw: search(*a, **kw)[:-1])
    factory = db_session_module.get_session_factory()
    with factory() as db:
        video = db.get(Video, match.ids["video1"])
        jobs_service.add_stats_job(db, LocalStorage(match.data_dir), video)
        db.commit()
    match.work()
    assert (
        len(match.get(f"/videos/{match.ids['video1']}/rallies"))
        == len(footage.truth[0].rallies) - 1
    )

    url = f"/events/{match.ids['event']}/score-check"
    [first, second] = match.put(url, sets=[[2, 1], [1, 1]])["sets"]
    assert (sum(first["missing"]), second["missing"]) == (1, [0, 0])
    place = first["places"][0]
    assert place["video_id"] == match.ids["video1"] and "serve_seen" in place["reasons"]
    found = place["found"]
    assert found["frame_start"] <= real.serve_frame <= real.landing_frame <= found["frame_end"]
    match.post(
        f"/videos/{match.ids['video1']}/rallies", **found, point_team_id=match.ids[real.winner]
    )
    match.work()
    checked = match.get(url)["sets"]
    assert [s["missing"] + s["surplus"] for s in checked] == [[0, 0, 0, 0]] * 2
