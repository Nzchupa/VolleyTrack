"""The demo event fills every screen without a model, a GPU or an own video (SPEC §5.14).

DE: Das Demo-Event füllt jeden Bildschirm ohne Modell, GPU oder eigenes Video.
"""

from __future__ import annotations

import pytest
from app_driver import App

from volleytrack.cv import ball as ball_cv
from volleytrack.cv import eco
from volleytrack.services import demo
from volleytrack.worker import processor as processor_module

pytestmark = pytest.mark.e2e


def _no_model(*_args, **_kwargs):
    raise AssertionError("the demo must not load a model")


def test_demo_event(empty_app: App, monkeypatch) -> None:
    for module in (processor_module, eco):
        monkeypatch.setattr(module, "UltralyticsDetector", _no_model)
    monkeypatch.setattr(ball_cv, "UltralyticsBallDetector", _no_model)
    app = empty_app
    event = app.post("/demo")["id"]
    assert app.post("/demo")["id"] == event  # a second press opens the same one
    app.work()
    assert app.post("/demo")["video_counts"] == {"processed": 1}

    truth = demo._match()
    video = app.get(f"/events/{event}/videos")[0]
    assert video["status"] == "processed"
    assert video["duration_s"] == pytest.approx(truth.frames / 25, abs=0.1)
    names = {team["id"]: team["name"] for team in app.get("/teams")}
    team = {key: next(i for i, n in names.items() if n == demo.TEAMS[key]) for key in "AB"}

    stats = app.get(f"/events/{event}/stats")
    players = {(p["team_id"], p["number"]): p for p in stats["players"].values() if p["number"]}
    assert set(players) == {(team[t], number) for t, number in truth.paths}
    for (t, number), player in ((key, players[(team[key[0]], key[1])]) for key in truth.paths):
        assert player["distance_m"] == pytest.approx(truth.distance_m(t, number), rel=0.12)

    # Points come from the ball, as for a real match (DE: Punkte aus dem Ball).
    winners = [names[r["point_team_id"]] for r in stats["rallies"]]
    assert winners == [demo.TEAMS[plan.winner] for plan in demo.PLANS]
    assert stats["score"]["sets"][0]["points"] == [3, 2]
    actions = app.get(f"/events/{event}/actions")
    assert actions["unknown_points"] == 0
    assert sum(p["points"] for p in actions["players"]) == 4  # the fifth was an error
    notes = app.get(f"/events/{event}/notes")
    assert [n["rally_no"] for n in notes] == [i + 1 for i in demo.NOTES]
    assert app.get(f"/events/{event}/report.pdf").content.startswith(b"%PDF")

    # Any preset still finds the drawn people (DE: jedes Preset findet die Figuren).
    app.post(f"/videos/{video['id']}/process", preset="eco")
    app.work()
    again = app.get(f"/events/{event}/stats")
    assert len(again["players"]) == len(stats["players"])

    # A new one after deleting it, with the same teams.
    # DE: Nach dem Löschen ein neues, mit denselben Teams.
    app.call("DELETE", f"/events/{event}")
    assert app.post("/demo")["id"] != event
    assert len(app.get("/teams")) == 2
