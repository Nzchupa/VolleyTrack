"""Jump heights and serve speeds per player (SPEC §5.9c).

DE: Sprunghöhen und Aufschlagtempo je Spieler.
"""

from __future__ import annotations

import json

import pytest

from volleytrack.db.models import Event, Job, User, Video
from volleytrack.services.measures import JUMPS_FILE, SERVES_FILE

FPS = 25.0


@pytest.fixture
def match(api, sample_video):
    """Player 7 of the first team is track 4, player 9 of the second track 5.

    Set 1 = rallies at frames 100–199 and 300–399, set 2 = 600–699.
    """
    client = api.client
    teams = [client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Вони")]
    event_id = client.post(
        "/api/events", json={"title": "E", "team_a_id": teams[0], "team_b_id": teams[1]}
    ).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]
    video = api.session.get(Video, video_id)
    video.fps, video.duration_s, video.status = FPS, 40.0, "processed"
    players = {
        f"player:{team}:{number}": {
            "label": f"№{number}",
            "team_id": team,
            "number": number,
            "track_ids": [track],
            "visible_s": 20.0,
        }
        for team, number, track in ((teams[0], 7, "4"), (teams[1], 9, "5"))
    }
    api.storage.save(f"{video.storage_dir}/stats.json", json.dumps({"players": players}).encode())
    rallies = [
        client.post(
            f"/api/videos/{video_id}/rallies", json={"frame_start": f, "frame_end": f + 99}
        ).json()["id"]
        for f in (100, 300, 600)
    ]
    client.patch(f"/api/rallies/{rallies[2]}", json={"set_start": True})
    api.session.query(Job).delete()
    api.session.commit()

    def save(jumps, serves):
        for name, data in ((JUMPS_FILE, jumps), (SERVES_FILE, serves)):
            api.storage.save(f"{video.storage_dir}/{name}", json.dumps(data).encode())

    return event_id, video_id, teams, rallies, save


def jump(track: str, frame: int, height_m: float) -> dict:
    place = {"x_m": 4.0, "y_m": 8.0}
    return {"track_id": track, "frame_idx": frame, "height_m": height_m, "error_m": 0.07, **place}


def serve(track: str, frame: int, speed_mps: float) -> dict:
    return {"track_id": track, "frame_idx": frame, "speed_mps": speed_mps, "error_mps": 1.0}


def test_jumps_and_serves_per_player_set_and_rally(api, match) -> None:
    event_id, video_id, teams, rallies, save = match
    url = f"/api/events/{event_id}/measures"
    seven, nine = f"player:{teams[0]}:7", f"player:{teams[1]}:9"
    assert api.client.get(url).json() == {
        "event_id": event_id,
        "players": {},
        "outdated": [video_id],
    }

    save(
        [
            jump("4", 20, 0.9),  # warming up (DE: Aufwärmen)
            jump("4", 150, 0.5),
            jump("4", 410, 0.6),  # just after the rally
            jump("5", 650, 0.4),
            jump("99", 150, 0.8),  # nobody's track
        ],
        {rallies[0]: serve("4", 110, 15.0), rallies[2]: serve("4", 610, 18.0)},
    )
    data = api.client.get(url).json()
    assert data["outdated"] == []
    assert set(data["players"]) == {seven, nine}
    player = data["players"][seven]
    assert (player["number"], player["team_id"]) == (7, teams[0])
    assert player["jumps"]["count"] == 2
    assert player["jumps"]["average"] == pytest.approx(0.55)
    assert player["jumps"]["moments"][0] == {
        "video_id": video_id,
        "t_s": 410 / FPS,
        "value": 0.6,
        "error": 0.07,
    }
    assert [m["value"] for m in player["serves"]["moments"]] == [18.0, 15.0]
    assert data["players"][nine]["serves"] is None

    first = api.client.get(url, params={"set_no": 1}).json()["players"]
    assert set(first) == {seven}
    assert first[seven]["serves"]["count"] == 1
    last = api.client.get(url, params={"rally_id": rallies[2]}).json()["players"]
    assert last[seven]["jumps"] is None
    assert last[seven]["serves"]["count"] == last[nine]["jumps"]["count"] == 1


def test_a_tagged_serve_names_the_server(api, match) -> None:
    event_id, video_id, teams, rallies, save = match
    save([], {rallies[0]: serve("4", 110, 15.0)})
    api.client.post(
        f"/api/videos/{video_id}/actions",
        json={"frame_idx": 115, "kind": "ace", "team_id": teams[1], "number": 12},
    )
    players = api.client.get(f"/api/events/{event_id}/measures").json()["players"]
    assert set(players) == {f"player:{teams[1]}:12"}
    assert players[f"player:{teams[1]}:12"]["serves"]["count"] == 1


def test_a_training_without_rallies_counts_every_jump(api, match) -> None:
    event_id, _, teams, rallies, save = match
    for rally_id in rallies:
        api.client.delete(f"/api/rallies/{rally_id}")
    save([jump("4", 20, 0.9)], {})
    players = api.client.get(f"/api/events/{event_id}/measures").json()["players"]
    assert players[f"player:{teams[0]}:7"]["jumps"]["count"] == 1


def test_only_the_owner_sees_them(api, match) -> None:
    event_id, *_ = match
    other = User(username="stranger")
    api.session.add(other)
    api.session.flush()
    api.session.get(Event, event_id).owner_id = other.id
    api.session.commit()
    assert api.client.get(f"/api/events/{event_id}/measures").status_code == 404
