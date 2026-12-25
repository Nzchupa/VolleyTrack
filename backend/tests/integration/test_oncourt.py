"""Lineups per rally for plus-minus (SPEC §5.9i).

DE: Aufstellungen je Ballwechsel für Plus-Minus.
"""

from __future__ import annotations

import io
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from volleytrack.db.models import Event, Job, User, Video

FPS = 25.0


@pytest.fixture
def match(api, sample_video):
    """Numbers 1–6 of the first team play rallies 0–99 and 200–299; in the second, 7 plays for 6.

    6 then waits beside the court. Track 6 of the second team has no number.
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

    def x_of(number: int, frame: int) -> float | None:
        if number == 6 and frame >= 200:
            return 10.4
        return None if number == 7 and frame < 200 else 1.0 + number

    # Every second frame only, as in a preset that skips some (DE: nur jedes zweite Bild).
    rows = [
        {"frame_idx": f, "track_id": str(number), "x_m": x_of(number, f)}
        for f in range(0, 300, 2)
        for number in range(1, 8)
        if x_of(number, f) is not None
    ]
    rows += [{"frame_idx": f, "track_id": "20", "x_m": 4.0} for f in range(0, 300, 2)]
    buffer = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows), buffer)
    api.storage.save(f"{video.storage_dir}/positions.parquet", buffer.getvalue())
    players = {
        f"player:{teams[0]}:{n}": {"team_id": teams[0], "number": n, "track_ids": [str(n)]}
        for n in range(1, 8)
    }
    players["slot:B1"] = {"team_id": teams[1], "number": None, "track_ids": ["20"]}
    api.storage.save(f"{video.storage_dir}/stats.json", json.dumps({"players": players}).encode())
    rallies = [
        client.post(
            f"/api/videos/{video_id}/rallies", json={"frame_start": f, "frame_end": f + 99}
        ).json()["id"]
        for f in (0, 200)
    ]
    client.patch(f"/api/rallies/{rallies[0]}", json={"point_team_id": teams[0]})
    api.session.query(Job).delete()
    api.session.commit()
    return event_id, video_id, teams, rallies


def test_lineup_and_winner_of_every_rally(api, match) -> None:
    event_id, video_id, teams, rallies = match
    data = api.client.get(f"/api/events/{event_id}/on-court").json()
    assert data["teams"] == teams
    first, second = data["rallies"]
    assert first == {
        "id": rallies[0],
        "video_id": video_id,
        "t_s": 0.0,
        "set_no": 1,
        "points_after": [1, 0],
        "point_team_id": teams[0],
        "replayed": False,
        "lineups": {
            teams[0]: {"numbers": [1, 2, 3, 4, 5, 6], "full": True},
            teams[1]: {"numbers": [], "full": False},
        },
    }
    assert second["t_s"] == 8.0
    assert second["point_team_id"] is None
    assert second["lineups"][teams[0]] == {"numbers": [1, 2, 3, 4, 5, 7], "full": True}


def test_a_tagged_player_was_on_the_court(api, match) -> None:
    event_id, video_id, teams, _ = match
    api.client.post(
        f"/api/videos/{video_id}/actions",
        json={"frame_idx": 50, "kind": "attack", "team_id": teams[1], "number": 12},
    )
    first, _ = api.client.get(f"/api/events/{event_id}/on-court").json()["rallies"]
    assert first["lineups"][teams[1]]["numbers"] == [12]


def test_without_two_teams_there_is_no_list(api) -> None:
    event_id = api.client.post("/api/events", json={"title": "T", "kind": "training"}).json()["id"]
    assert api.client.get(f"/api/events/{event_id}/on-court").json()["rallies"] == []


def test_only_the_owner_sees_it(api, match) -> None:
    event_id, *_ = match
    other = User(username="stranger")
    api.session.add(other)
    api.session.flush()
    api.session.get(Event, event_id).owner_id = other.id
    api.session.commit()
    assert api.client.get(f"/api/events/{event_id}/on-court").status_code == 404
