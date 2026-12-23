"""Bad input gets a 4xx answer, never a 500 (SPEC §6).

DE: Fehlerhafte Eingaben ergeben 4xx, nie 500 (SPEC §6).
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from volleytrack.db.models import Calibration, Event, Rally, Team, User, Video

GOOD_POINTS = {
    "corner_bl": [100, 900],
    "corner_br": [1800, 900],
    "attack_bl": [400, 500],
    "attack_br": [1500, 500],
}


@pytest.fixture
def video_id(api, sample_video) -> str:
    user_id = api.session.scalar(select(User.id).where(User.username == "local"))
    event = Event(owner_id=user_id, kind="match", title="Матч")
    api.session.add(event)
    api.session.flush()
    video = Video(
        owner_id=user_id,
        event_id=event.id,
        original_filename="a.mp4",
        storage_dir=f"{user_id}/{event.id}/v",
        status="proxy_ready",
        fps=25.0,
        duration_s=1.0,
    )
    api.session.add(video)
    api.session.commit()
    proxy = api.storage.path_for(f"{video.storage_dir}/proxy.mp4")
    proxy.parent.mkdir(parents=True, exist_ok=True)
    proxy.write_bytes(sample_video.read_bytes())
    return video.id


def _team(api, name: str = "A") -> str:
    return api.client.post("/api/teams", json={"name": name}).json()["id"]


def test_player_number_is_unique_and_a_jersey_number(api) -> None:
    team_id = _team(api)
    url = f"/api/teams/{team_id}/players"
    assert api.client.post(url, json={"number": 7}).status_code == 201
    again = api.client.post(url, json={"number": 7})
    assert again.status_code == 409
    assert again.json()["detail"] == "player number already exists"
    for number in (0, -1, 100):
        assert api.client.post(url, json={"number": number}).status_code == 422
    assert [p["number"] for p in api.client.get(url).json()] == [7]


@pytest.mark.parametrize("colour", ["red", "#12", "#12345G", ""])
def test_bad_team_colour(api, colour) -> None:
    bad = {"name": "A", "color_primary": colour}
    assert api.client.post("/api/teams", json=bad).status_code == 422
    team_id = _team(api)
    patch = api.client.patch(f"/api/teams/{team_id}", json={"color_libero": colour})
    assert patch.status_code == 422


def test_patch_cannot_clear_a_required_field(api, video_id) -> None:
    team_id = _team(api)
    event_id = api.client.get("/api/events").json()[0]["id"]
    assert api.client.patch(f"/api/teams/{team_id}", json={"name": None}).status_code == 422
    assert api.client.patch(f"/api/events/{event_id}", json={"title": None}).status_code == 422
    order = api.client.patch(f"/api/videos/{video_id}", json={"order_index": None})
    assert order.status_code == 422
    # Optional fields still can be cleared.
    assert api.client.patch(f"/api/teams/{team_id}", json={"color_libero": None}).status_code == 200
    assert api.client.patch(f"/api/events/{event_id}", json={"date": None}).status_code == 200


def test_event_kind_and_foreign_team(api) -> None:
    assert api.client.post("/api/events", json={"title": "x", "kind": "party"}).status_code == 422
    other = api.session.scalar(select(User).where(User.username == "other"))
    foreign = Team(owner_id=other.id, name="B", color_primary="#FFFFFF")
    api.session.add(foreign)
    api.session.commit()
    created = api.client.post("/api/events", json={"title": "x", "team_a_id": foreign.id})
    assert created.status_code == 422


def test_frame_past_the_end(api, video_id) -> None:
    url = f"/api/videos/{video_id}/frame"
    assert api.client.get(url, params={"idx": 24}).status_code == 200
    assert api.client.get(url, params={"idx": 25}).status_code == 404
    assert api.client.get(url, params={"idx": 9999}).status_code == 404
    assert api.client.get(url, params={"idx": -1}).status_code == 422


@pytest.mark.parametrize(
    "points",
    [
        {**GOOD_POINTS, "middle": [1, 1]},
        {"corner_bl": [100, 900]},
        {},
        {name: [i * 10, i * 10] for i, name in enumerate(GOOD_POINTS)},
        dict.fromkeys(GOOD_POINTS, [5, 5]),
    ],
    ids=["unknown", "one", "none", "on a line", "same place"],
)
def test_bad_calibration_points(api, video_id, points) -> None:
    body = {"frame_idx": 0, "points": points, "width": 1920, "height": 1080}
    url = f"/api/videos/{video_id}/calibration"
    assert api.client.post(f"{url}/preview", json=body).status_code == 422
    assert api.client.put(url, json=body).status_code == 422
    assert api.session.scalar(select(Calibration)) is None


def test_reversed_rally_is_refused(api, video_id) -> None:
    url = f"/api/videos/{video_id}/rallies"
    for start, end in ((50, 10), (10, 10), (-5, 10)):
        bad = api.client.post(url, json={"frame_start": start, "frame_end": end})
        assert bad.status_code == 422
    rally = api.client.post(url, json={"frame_start": 10, "frame_end": 50}).json()
    assert api.client.patch(f"/api/rallies/{rally['id']}", json={"frame_end": 5}).status_code == 422
    (listed,) = api.client.get(url).json()
    assert (listed["frame_start"], listed["frame_end"]) == (10, 50)


def test_deleted_team_leaves_no_links(api, video_id) -> None:
    team_id = _team(api)
    api.session.add(
        Rally(
            video_id=video_id,
            frame_start=0,
            frame_end=10,
            source="manual",
            point_team_id=team_id,
            point_source="manual",
            serving_team_id=team_id,
            serving_source="manual",
        )
    )
    api.session.commit()
    body = {
        "frame_idx": 0,
        "points": GOOD_POINTS,
        "width": 1920,
        "height": 1080,
        "near_side_team_id": team_id,
    }
    assert api.client.put(f"/api/videos/{video_id}/calibration", json=body).status_code == 200
    assert api.client.delete(f"/api/teams/{team_id}").status_code == 204

    api.session.expire_all()
    rally = api.session.scalar(select(Rally))
    assert (rally.point_team_id, rally.point_source) == (None, None)
    assert (rally.serving_team_id, rally.serving_source) == (None, None)
    assert api.session.scalar(select(Calibration)).near_side_team_id is None
