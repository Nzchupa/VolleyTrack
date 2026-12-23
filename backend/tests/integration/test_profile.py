"""A player from event to event (SPEC §5.10a). DE: Ein Spieler von Event zu Event."""

from __future__ import annotations

import json

from volleytrack.db.models import Team, User, Video


def _event(api, title, date, teams=(None, None), *, kind="match", distance=None, estimated=0.0):
    client = api.client
    event_id = client.post(
        "/api/events",
        json={"title": title, "date": date, "kind": kind,
              "team_a_id": teams[0], "team_b_id": teams[1]},
    ).json()["id"]  # fmt: skip
    files = {"file": ("a.mp4", b"x", "video/mp4")}
    video_id = client.post(f"/api/events/{event_id}/videos", files=files).json()["id"]
    if distance is not None:
        team = next(t for t in (*teams, api.ours) if t)
        player = {
            "track_ids": ["1"], "label": "7", "team_id": team, "number": 7, "visible_s": 120.0,
            "distance_m": distance, "max_speed_mps": 4.0, "sprints": 2, "zones_pct": {"1": 1.0},
        }  # fmt: skip
        if estimated is not None:
            player["estimated_s"] = estimated
        stats = {"players": {f"player:{team}:7": player}}
        video = api.session.get(Video, video_id)
        api.storage.save(f"{video.storage_dir}/stats.json", json.dumps(stats).encode())
    return event_id, video_id


def test_profile_in_order_of_dates(api) -> None:
    client = api.client
    ours, theirs = (client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Ви"))
    api.ours = ours
    _event(api, "Друга", "2026-11-05", (theirs, ours))  # nothing about this player
    newer, video = _event(api, "Третя", "2026-12-05", (ours, theirs), distance=100.0)
    older, _ = _event(api, "Перша", "2026-10-05", (ours, theirs), distance=300.0, estimated=None)
    training, _ = _event(api, "Тренування", None, kind="training", distance=50.0)
    for number, kind in ((7, "ace"), (8, "error")):
        client.post(
            f"/api/videos/{video}/actions",
            json={"frame_idx": 1, "kind": kind, "team_id": ours, "number": number},
        )

    profile = client.get(f"/api/teams/{ours}/numbers/7/profile").json()
    events = profile["events"]
    assert (profile["team"], profile["number"]) == ("Ми", 7)
    assert [e["event_id"] for e in events] == [older, newer, training]
    assert [e["outdated"] for e in events] == [True, False, False]
    assert events[1]["stats"]["distance_per_min"] == 50.0
    assert events[1]["opponent"] == "Ви"
    assert events[1]["actions"]["points"] == 1 and events[1]["actions"]["errors"] == 0
    assert events[0]["actions"] is None

    # Only tagged, never tracked (DE: nur markiert, nie verfolgt).
    (only,) = client.get(f"/api/teams/{ours}/numbers/8/profile").json()["events"]
    assert (only["stats"], only["outdated"], only["actions"]["errors"]) == (None, False, 1)
    assert client.get(f"/api/teams/{ours}/numbers/55/profile").json()["events"] == []


def test_profile_of_another_owners_team(api) -> None:
    other = api.session.query(User).filter_by(username="other").one()
    team = Team(owner_id=other.id, name="Чужа")
    api.session.add(team)
    api.session.commit()
    assert api.client.get(f"/api/teams/{team.id}/numbers/7/profile").status_code == 404
