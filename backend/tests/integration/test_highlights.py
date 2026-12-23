"""The best rallies and clips of single actions (SPEC §5.12b).

DE: Die besten Ballwechsel und Ausschnitte einzelner Aktionen.
"""

from __future__ import annotations

import json

import pytest

from volleytrack.db.models import Event, Job, User, Video
from volleytrack.services import plays as plays_service
from volleytrack.services import video_export

FPS = 25


@pytest.fixture
def match(api, sample_video):
    """One video of 100 s with rallies at 10–16 s, 30–50 s and 70–76 s."""
    client = api.client
    ours, theirs = (client.post("/api/teams", json={"name": n}).json()["id"] for n in ("Ми", "Ви"))
    event_id = client.post(
        "/api/events", json={"title": "E", "team_a_id": ours, "team_b_id": theirs}
    ).json()["id"]
    files = {"file": ("s.mp4", sample_video.read_bytes(), "video/mp4")}
    video_id = client.post(f"/api/events/{event_id}/videos", files=files).json()["id"]
    video = api.session.get(Video, video_id)
    video.fps, video.duration_s = FPS, 100.0
    api.storage.save(f"{video.storage_dir}/proxy.mp4", sample_video.read_bytes())
    api.session.commit()
    rallies = [
        client.post(
            f"/api/videos/{video_id}/rallies",
            json={"frame_start": start * FPS, "frame_end": end * FPS},
        ).json()["id"]
        for start, end in ((10, 16), (30, 50), (70, 76))
    ]
    return event_id, video, ours, theirs, rallies


def _touch(second, kind, team_id, number, confidence=0.8) -> dict:
    return {
        "frame": round(second * FPS), "kind": kind, "team_id": team_id, "number": number,
        "confidence": confidence, "x_m": 4.0, "y_m": 8.0, "z_m": 2.5, "speed_mps": 15.0,
        "side": 0,
    }  # fmt: skip


def _plays(api, video, plays: dict[str, list[dict]]) -> None:
    plays_service.path(api.storage, video).write_text(
        json.dumps({key: {"touches": touches} for key, touches in plays.items()})
    )


def _win(api, rally_id: str, team_id: str) -> None:
    api.client.patch(f"/api/rallies/{rally_id}", json={"point_team_id": team_id})


def _clips(api, event_id: str, status: int = 201, **body) -> list[dict]:
    response = api.client.post(f"/api/events/{event_id}/reels", json=body)
    assert response.status_code == status, response.text
    if status != 201:
        return []
    job = api.session.get(Job, response.json()["id"])
    key = video_export.options_key(api.session.get(Video, job.video_id), job.id)
    return json.loads(api.storage.path_for(key).read_text())["clips"]


def test_long_rallies_and_clear_winners_come_first(api, match) -> None:
    event_id, video, ours, theirs, (short, long, ace) = match
    _plays(api, video, {
        long: [
            _touch(31, "serve", theirs, 3), _touch(33, "reception", ours, 1),
            _touch(36, "attack", ours, 7), _touch(37, "dig", theirs, 5),
            _touch(40, "attack", theirs, 9), _touch(41, "dig", ours, 1),
            _touch(44, "attack", ours, 7), _touch(45, "dig", theirs, 5),
            _touch(49, "attack", ours, 7),
        ],
        ace: [_touch(71, "serve", ours, 4)],
    })  # fmt: skip
    _win(api, long, ours)
    _win(api, ace, ours)
    data = api.client.get(f"/api/events/{event_id}/highlights").json()
    rated = {r["id"]: r for r in data["rallies"]}
    assert rated[long]["score"] > rated[ace]["score"] > rated[short]["score"]
    assert rated[long]["reasons"] == ["long", "defence", "attack"]
    assert (rated[ace]["reasons"], rated[short]["reasons"]) == (["ace"], [])
    assert rated[long]["length_s"] == 20
    won = [(a["kind"], a["number"], a["frame_idx"] / FPS) for a in data["actions"] if a["won"]]
    assert won == [("attack", 7, 49), ("ace", 4, 71)]

    # The other team won after all: no winning attack, and what the owner denies is gone.
    # DE: Doch das andere Team gewann: kein Punktschlag; Verneintes verschwindet.
    _win(api, long, theirs)
    body = {"frame_idx": 37 * FPS, "kind": "none", "team_id": theirs, "number": 5}
    api.client.post(f"/api/videos/{video.id}/actions", json=body)
    after = api.client.get(f"/api/events/{event_id}/highlights").json()
    assert after["rallies"][1]["reasons"] == ["long"]
    assert len(after["actions"]) == len(data["actions"]) - 1


def test_the_last_rally_of_a_set_counts_for_more(api, match) -> None:
    event_id, video, ours, theirs, _ = match
    # 24:23 after the three rallies of the fixture and 45 short ones more.
    for i in range(45):
        start = 77 * FPS + 10 * i
        body = {"frame_start": start, "frame_end": start + 5}
        api.client.post(f"/api/videos/{video.id}/rallies", json=body)
    rallies = api.client.get(f"/api/events/{event_id}/highlights").json()["rallies"]
    for i, rally in enumerate(rallies):
        _win(api, rally["id"], ours if i % 2 == 0 or i == 47 else theirs)
    rated = api.client.get(f"/api/events/{event_id}/highlights").json()["rallies"]
    assert rated[-1]["reasons"] == ["set_end"]
    assert rated[-2]["reasons"] == ["tight"]
    assert rated[20]["reasons"] == []


def test_actions_become_clips_with_their_words(api, match) -> None:
    event_id, video, ours, theirs, (first, second, _) = match
    _plays(api, video, {
        first: [_touch(12, "attack", ours, 7), _touch(15, "tip", ours, None)],
        second: [_touch(35, "attack", ours, 7), _touch(41, "attack", ours, 7)],
    })  # fmt: skip
    _win(api, first, ours)
    actions = api.client.get(f"/api/events/{event_id}/highlights").json()["actions"]
    ids = [a["id"] for a in actions]
    clips = _clips(api, event_id, action_ids=ids)
    # Two actions 3 s apart are one clip; 6 s apart the second begins where the first ended.
    # DE: Bei 3 s Abstand ein Ausschnitt; bei 6 s beginnt der zweite am Ende des ersten.
    assert [(c["frame_start"] / FPS, c["frame_end"] / FPS) for c in clips] == [
        (8, 18), (31, 38), (38, 44),
    ]  # fmt: skip
    assert clips[0]["seconds"] == 10
    assert [c["caption"] for c in clips] == [
        ["Розіграш 1 · Сет 1 · 0:0", "Атака · №7 · Ми", "Скидка · Ми · очко"],
        ["Розіграш 2 · Сет 1 · 1:0", "Атака · №7 · Ми"],
        ["Розіграш 2 · Сет 1 · 1:0", "Атака · №7 · Ми"],
    ]
    # Together with its rally an action is not shown twice.
    # DE: Zusammen mit ihrem Ballwechsel erscheint eine Aktion nicht doppelt.
    (clip,) = _clips(api, event_id, rally_ids=[first], action_ids=ids[:2])
    assert (clip["frame_start"] / FPS, clip["frame_end"] / FPS) == (9, 18)
    assert clip["caption"] == clips[0]["caption"]
    _clips(api, event_id, status=409, action_ids=["auto:nope:0"])


def test_other_owners_see_nothing(api, match) -> None:
    event_id, video, ours, _, _ = match
    other = api.session.query(User).filter_by(username="other").one()
    api.session.get(Event, event_id).owner_id = other.id
    api.session.commit()
    assert api.client.get(f"/api/events/{event_id}/highlights").status_code == 404
    assert (
        api.client.post(f"/api/events/{event_id}/reels", json={"action_ids": ["x"]}).status_code
        == 404
    )
