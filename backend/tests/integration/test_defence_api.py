"""Holes in the defence through the API: who stood where when the ball came down (SPEC §5.9j).

DE: Lücken in der Abwehr über die API: wer wo stand, als der Ball aufkam.
"""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from volleytrack.db.models import Player, Track, User, Video
from volleytrack.services import plays as plays_service

FPS = 25.0


@pytest.fixture()
def match(api, sample_video):
    client = api.client
    ours, theirs = (client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Ви"))
    event_id = client.post(
        "/api/events", json={"title": "E", "team_a_id": ours, "team_b_id": theirs}
    ).json()["id"]
    video_id = client.post(
        f"/api/events/{event_id}/videos",
        files={"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")},
    ).json()["id"]
    video = api.session.get(Video, video_id)
    video.fps, video.duration_s = FPS, 40.0
    api.session.commit()
    rally = client.post(
        f"/api/videos/{video_id}/rallies", json={"frame_start": 100, "frame_end": 200}
    ).json()["id"]
    client.patch(f"/api/rallies/{rally}", json={"point_team_id": ours})
    touch = {"z_m": 2.5, "speed_mps": 15.0, "confidence": 0.8, "track_no": 1, "identity": None}
    plays = {
        rally: {
            "touches": [
                {"frame": 105, "kind": "serve", "team_id": theirs, "number": 5, "side": 1,
                 "x_m": 2.0, "y_m": 18.5, **touch},
                {"frame": 135, "kind": "reception", "team_id": ours, "number": 1, "side": 0,
                 "x_m": 5.0, "y_m": 3.0, **touch},
                {"frame": 180, "kind": "attack", "team_id": ours, "number": 3, "side": 0,
                 "x_m": 1.0, "y_m": 8.5, **touch},
            ],
            "ending": {"frame": 195, "result": "in", "x_m": 8.0, "y_m": 16.0, "side": 1,
                       "seen": True},
        }
    }  # fmt: skip
    plays_service.path(api.storage, video).write_text(json.dumps(plays))
    return event_id, video, ours, theirs, rally


def _stand(api, video, tracks: list[tuple[int, str, int | None, list[tuple[int, float, float]]]]):
    """Tracks of (number, team, jersey number, places by frame) as the pipeline leaves them."""
    owner = api.session.query(User).first().id
    rows = []
    for track_no, team_id, number, places in tracks:
        player = None
        if number is not None:
            player = Player(owner_id=owner, team_id=team_id, number=number)
            api.session.add(player)
            api.session.flush()
        api.session.add(
            Track(video_id=video.id, track_no=track_no, team_id=team_id, frame_from=0, frame_to=400,
                  player_id=player.id if player else None)
        )  # fmt: skip
        rows += [
            {"frame_idx": f, "track_id": str(track_no), "x_m": x, "y_m": y} for f, x, y in places
        ]
    api.session.commit()
    pq.write_table(
        pa.Table.from_pylist(rows),
        api.storage.path_for(f"{video.storage_dir}/positions.parquet"),
    )


def test_the_closest_player_of_the_team_when_the_ball_came_down(api, match) -> None:
    event_id, video, ours, theirs, rally = match
    _stand(api, video, [
        (1, theirs, 7, [(100, 8.0, 16.0), (195, 5.0, 16.0)]),  # had been there, but left
        (2, theirs, None, [(193, 8.0, 14.5)]),  # hidden in the very frame, seen just before
        (3, ours, 3, [(195, 8.0, 15.9)]),  # the other team does not defend here
        (4, theirs, 9, [(150, 8.0, 16.0)]),  # not seen at that time
    ])  # fmt: skip
    data = api.client.get(f"/api/events/{event_id}/defence").json()
    (fall,) = data["falls"]
    assert (fall["team_id"], fall["how"], fall["t_s"]) == (theirs, "untouched", 7.8)
    assert fall["at"] == {"x_m": 1.0, "y_m": 2.0}
    assert fall["hit"] == {"kind": "attack", "team_id": ours, "number": 3}
    assert [(p["number"], p["away_m"]) for p in fall["players"]] == [(None, 1.5), (7, 3.0)]
    assert fall["players"][0]["at"] == {"x_m": 1.0, "y_m": 3.5}
    assert fall["number"] is None
    assert [(h["team_id"], h["number"]) for h in data["held"]] == [(ours, 1)]


def test_scope_replay_and_missing_positions(api, match) -> None:
    event_id, _, ours, _, rally = match
    url = f"/api/events/{event_id}/defence"
    assert api.client.get(url).json()["falls"][0]["players"] == []
    assert len(api.client.get(url, params={"rally_id": rally}).json()["falls"]) == 1
    assert len(api.client.get(url, params={"set_no": 1}).json()["falls"]) == 1
    other = api.client.get(url, params={"set_no": 2}).json()
    assert (other["falls"], other["held"]) == ([], [])
    assert api.client.get("/api/events/nope/defence").status_code == 404
