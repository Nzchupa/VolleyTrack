"""Real score beside the counted one: saving, places, set borders, adding a rally (SPEC §5.8d).

DE: Echter Spielstand neben dem gezählten: speichern, Stellen, Satzgrenzen, Ballwechsel anlegen.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from volleytrack.db.models import Event, Rally, Setting, User, Video
from volleytrack.services import plays as plays_service

FPS = 25.0


@pytest.fixture
def match(api, sample_video):
    """Two short sets; in the first the third point, ours, was lost.

    DE: Zwei kurze Sätze; im ersten ging der dritte Punkt verloren, unserer.
    """
    client, session = api.client, api.session
    ours, theirs = (client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Ви"))
    event_id = client.post(
        "/api/events", json={"title": "E", "team_a_id": ours, "team_b_id": theirs}
    ).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]
    video = session.get(Video, video_id)
    video.fps, video.duration_s = FPS, 1000.0
    starts = [60, 90, 150, 180, 210, 500, 530, 560]
    winners = [ours, theirs, ours, ours, theirs, theirs, theirs, ours]
    ids = []
    for start, winner in zip(starts, winners, strict=True):
        rally = Rally(
            video_id=video_id, frame_start=int(start * FPS), frame_end=int((start + 10) * FPS),
            source="auto", point_team_id=winner, point_source="auto",
        )  # fmt: skip
        session.add(rally)
        session.flush()
        ids.append(rally.id)
    session.commit()
    file = api.storage.path_for(f"{video.storage_dir}/{plays_service.MISSED_FILE}")
    lost = {"frame_start": 118 * 25, "frame_end": 124 * 25, "serving_team_id": theirs}
    file.write_text(json.dumps([lost]))
    return SimpleNamespace(event=event_id, video=video_id, ours=ours, theirs=theirs, ids=ids)


def _save(api, match, sets, status=200):
    response = api.client.put(f"/api/events/{match.event}/score-check", json={"sets": sets})
    assert response.status_code == status, response.text
    return response.json()


def _get(api, match):
    return api.client.get(f"/api/events/{match.event}/score-check").json()


def test_the_lost_rally_is_found_and_added(api, match) -> None:
    empty = _get(api, match)
    assert (empty["real"], empty["sets"], empty["rallies"]) == ([], [], 8)

    data = _save(api, match, [[4, 2], [1, 2]])
    first, second = data["sets"]
    assert (first["counted"], first["missing"], first["surplus"]) == ([3, 2], [1, 0], [0, 0])
    assert (second["counted"], second["places"]) == ([1, 2], [])
    place = first["places"][0]
    assert (place["kind"], place["level"], place["rally_no"]) == ("missed", "high", 2)
    assert place["found"] == {"frame_start": 118 * 25, "frame_end": 124 * 25}
    assert place["points_before"] == [1, 1]

    # One set by the rules, two in truth (DE: nach den Regeln ein Satz, in Wahrheit zwei).
    assert data["borders_differ"] and [s["rally_no"] for s in data["set_starts"]] == [6]
    moved = api.client.post(f"/api/events/{match.event}/score-check/set-starts").json()
    assert not moved["borders_differ"]
    score = api.client.get(f"/api/events/{match.event}/score").json()
    assert [s["points"] for s in score["sets"]] == [[3, 2], [1, 2]]

    added = api.client.post(
        f"/api/videos/{match.video}/rallies",
        json={**place["found"], "point_team_id": match.ours},
    )
    assert added.status_code == 201
    assert (added.json()["point_team_id"], added.json()["point_source"]) == (match.ours, "manual")
    first = _get(api, match)["sets"][0]
    assert (first["counted"], first["missing"], first["places"]) == ([4, 2], [0, 0], [])


def test_a_rally_is_added_only_for_a_team_of_the_event(api, match) -> None:
    other = api.client.post("/api/teams", json={"name": "Інші"}).json()["id"]
    body = {"frame_start": 3000, "frame_end": 3100, "point_team_id": other}
    response = api.client.post(f"/api/videos/{match.video}/rallies", json=body)
    assert response.status_code == 422


def test_score_follows_swapped_teams_and_can_be_forgotten(api, match) -> None:
    _save(api, match, [[4, 2]])
    swap = {"team_a_id": match.theirs, "team_b_id": match.ours}
    api.client.patch(f"/api/events/{match.event}", json=swap)
    assert _get(api, match)["real"] == [[2, 4]]
    # It is no setting of the app (DE: keine Einstellung der App).
    assert not any("score" in key for key in api.client.get("/api/settings").json())
    assert _save(api, match, [])["real"] == []

    _save(api, match, [[2, 4]])
    assert api.client.delete(f"/api/events/{match.event}").status_code == 204
    assert api.session.query(Setting).count() == 0


def test_wrong_input_and_foreign_events(api, match) -> None:
    _save(api, match, [[25, -1]], 422)
    _save(api, match, [[25, 20]] * 6, 422)
    event = api.session.get(Event, match.event)
    event.owner_id = api.session.query(User).filter_by(username="other").one().id
    api.session.commit()
    url = f"/api/events/{match.event}/score-check"
    assert api.client.get(url).status_code == 404
    assert api.client.put(url, json={"sets": [[25, 20]]}).status_code == 404
    assert api.client.post(f"{url}/set-starts").status_code == 404


def test_without_teams_there_is_nothing_to_compare(api) -> None:
    event_id = api.client.post("/api/events", json={"title": "E"}).json()["id"]
    url = f"/api/events/{event_id}/score-check"
    assert api.client.get(url).json()["needs_teams"]
    assert api.client.put(url, json={"sets": [[25, 20]]}).status_code == 422
