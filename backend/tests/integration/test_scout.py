"""A team over all its events (SPEC §5.9h). DE: Ein Team über alle seine Events."""

from __future__ import annotations

from volleytrack.db.models import Team, User, Video

FPS = 25


def _match(api, title, date, teams) -> tuple[str, str, list[str]]:
    client = api.client
    event_id = client.post(
        "/api/events",
        json={"title": title, "date": date, "team_a_id": teams[0], "team_b_id": teams[1]},
    ).json()["id"]
    files = {"file": ("a.mp4", b"x", "video/mp4")}
    video_id = client.post(f"/api/events/{event_id}/videos", files=files).json()["id"]
    video = api.session.get(Video, video_id)
    video.fps, video.duration_s = FPS, 100.0
    api.session.commit()
    rallies = [
        client.post(
            f"/api/videos/{video_id}/rallies",
            json={"frame_start": start * FPS, "frame_end": (start + 10) * FPS},
        ).json()["id"]
        for start in (10, 40)
    ]
    return event_id, video_id, rallies


def _tag(api, video_id, second, kind, team_id, number) -> None:
    response = api.client.post(
        f"/api/videos/{video_id}/actions",
        json={"frame_idx": round(second * FPS), "kind": kind, "team_id": team_id, "number": number},
    )
    assert response.status_code == 201


def test_team_over_its_matches(api) -> None:
    client = api.client
    ours, rival, third = (
        client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Вони", "Треті")
    )
    older, _, _ = _match(api, "Перша", "2026-10-05", (rival, third))
    newer, video, rallies = _match(api, "Друга", "2026-11-05", (ours, rival))
    _match(api, "Без них", "2026-12-05", (ours, third))
    _tag(api, video, 10, "serve", ours, 2)
    _tag(api, video, 11, "reception", rival, 4)
    _tag(api, video, 12.5, "set", rival, 1)
    _tag(api, video, 13.5, "attack", rival, 9)
    for rally_id, server in zip(rallies, (ours, rival), strict=True):
        client.patch(
            f"/api/rallies/{rally_id}", json={"point_team_id": rival, "serving_team_id": server}
        )

    data = client.get(f"/api/teams/{rival}/scout").json()
    assert data["team"] == "Вони"
    assert [(e["event_id"], e["opponent"]) for e in data["events"]] == [
        (newer, "Ми"),
        (older, "Треті"),
    ]
    match = data["events"][0]
    (attack,) = match["shots"]
    assert (attack["number"], attack["result"], attack["phase"], attack["setter"]) == (
        9,
        "point",
        "reception",
        {"number": 1},
    )
    assert [r["number"] for r in match["receptions"]] == [4]
    assert match["serve"] == {"won": 1, "of": 1}
    assert match["receive"] == {"won": 1, "of": 1}
    assert data["events"][1]["shots"] == []


def test_scouting_another_owners_team(api) -> None:
    other = api.session.query(User).filter_by(username="other").one()
    team = Team(owner_id=other.id, name="Чужа")
    api.session.add(team)
    api.session.commit()
    assert api.client.get(f"/api/teams/{team.id}/scout").status_code == 404
