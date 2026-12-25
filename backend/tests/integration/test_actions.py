"""Actions tagged by the owner: CRUD, owner scoping, counting rules (SPEC §5.9a).

DE: Vom Besitzer markierte Aktionen: CRUD, Besitzertrennung, Zählregeln.
"""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from volleytrack.db.models import ActionTag, User, Video
from volleytrack.services import plays as plays_service

FPS = 25.0


@pytest.fixture
def match(api, sample_video):
    """Two teams, rallies at frames 100–200 and 400–500; the second starts set 2."""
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
    rallies = [
        client.post(
            f"/api/videos/{video_id}/rallies", json={"frame_start": f, "frame_end": f + 100}
        ).json()["id"]
        for f in (100, 400)
    ]
    client.patch(f"/api/rallies/{rallies[1]}", json={"set_start": True})
    return event_id, video_id, ours, theirs, rallies


def _tag(client, video_id, frame_idx, kind, team_id, number=7, status=201):
    response = client.post(
        f"/api/videos/{video_id}/actions",
        json={"frame_idx": frame_idx, "kind": kind, "team_id": team_id, "number": number},
    )
    assert response.status_code == status, response.text
    return response.json()


def _rows(client, event_id, **scope):
    data = client.get(f"/api/events/{event_id}/actions", params=scope).json()
    return {(p["team_id"], p["number"]): p for p in data["players"]}, data["unknown_points"]


def test_who_won_the_point(api, match) -> None:
    client = api.client
    event_id, video_id, ours, theirs, rallies = match
    _tag(client, video_id, 100, "serve", theirs, 3)
    _tag(client, video_id, 130, "reception", ours)
    _tag(client, video_id, 150, "attack", ours)
    _tag(client, video_id, 160, "attack", theirs, 3)
    last = _tag(client, video_id, 200, "attack", ours)

    # Nobody entered the winner yet.
    rows, unknown = _rows(client, event_id)
    assert (rows[(ours, 7)]["attacks"], rows[(ours, 7)]["points"], unknown) == (2, 0, 1)
    client.patch(f"/api/rallies/{rallies[0]}", json={"point_team_id": ours})
    rows, unknown = _rows(client, event_id)
    assert (rows[(ours, 7)]["attack_points"], rows[(ours, 7)]["points"], unknown) == (1, 1, 0)
    # The other team won: the last attack was no point.
    client.patch(f"/api/rallies/{rallies[0]}", json={"point_team_id": theirs})
    rows, _ = _rows(client, event_id)
    assert rows[(ours, 7)]["points"] == rows[(theirs, 3)]["points"] == 0

    # Ended by a mistake: the attack before it did not win the point.
    client.patch(f"/api/rallies/{rallies[0]}", json={"point_team_id": ours})
    error = _tag(client, video_id, 205, "error", theirs, None)
    rows, _ = _rows(client, event_id)
    assert rows[(ours, 7)]["points"] == 0
    assert rows[(theirs, None)]["errors"] == 1
    # The unnamed player comes last in the team, team A before team B.
    assert list(rows) == [(ours, 7), (theirs, 3), (theirs, None)]

    for tag in (error, last):
        assert client.delete(f"/api/actions/{tag['id']}").status_code == 204
    assert client.delete(f"/api/actions/{last['id']}").status_code == 404
    assert len(client.get(f"/api/videos/{video_id}/actions").json()) == 4


def test_ace_is_a_serve_and_tags_near_a_rally_belong_to_it(api, match) -> None:
    client = api.client
    event_id, video_id, ours, _, rallies = match
    _tag(client, video_id, 200 + int(2.9 * FPS), "ace", ours)  # late key, still rally 1
    _tag(client, video_id, 300, "block", ours)  # 4 s from both rallies: a break
    _tag(client, video_id, 390, "serve", ours)  # just before rally 2
    rows, unknown = _rows(client, event_id)
    row = rows[(ours, 7)]
    assert (row["serves"], row["aces"], row["points"], row["blocks"], unknown) == (2, 1, 1, 1, 0)
    first = _rows(client, event_id, set_no=1)[0][(ours, 7)]
    assert (first["serves"], first["aces"], first["blocks"]) == (1, 1, 0)
    second = _rows(client, event_id, rally_id=rallies[1])[0][(ours, 7)]
    assert (second["serves"], second["aces"]) == (1, 0)
    assert _rows(client, event_id, set_no=9) == ({}, 0)


def test_bad_input_and_other_owners(api, match) -> None:
    client, session = api.client, api.session
    event_id, video_id, ours, theirs, _ = match
    _tag(client, video_id, 100, "dance", ours, status=422)
    _tag(client, video_id, 100, "serve", ours, 0, status=422)
    _tag(client, video_id, -1, "serve", ours, status=422)
    _tag(client, video_id, 5000, "serve", ours, status=422)
    _tag(client, video_id, 100, "serve", "nope", status=404)
    _tag(client, "nope", 100, "serve", ours, status=404)
    assert client.get("/api/videos/nope/actions").status_code == 404
    assert client.get("/api/events/nope/actions").status_code == 404

    other = session.scalar(select(User).where(User.username == "other"))
    session.add(
        ActionTag(
            id="x", owner_id=other.id, video_id=video_id, frame_idx=1, kind="serve", team_id=ours
        )
    )
    session.commit()
    assert client.get(f"/api/videos/{video_id}/actions").json() == []
    assert client.delete("/api/actions/x").status_code == 404

    # A deleted team takes its tags along, like its lineups.
    # DE: Ein gelöschtes Team nimmt seine Markierungen mit, wie seine Aufstellungen.
    _tag(client, video_id, 100, "serve", ours)
    _tag(client, video_id, 100, "attack", theirs)
    client.delete(f"/api/teams/{ours}")
    assert [t["kind"] for t in client.get(f"/api/videos/{video_id}/actions").json()] == ["attack"]


def _found(frame, kind, team_id, number=5) -> dict:
    place = {"x_m": 4.0, "y_m": 8.0, "z_m": 2.5, "speed_mps": 15.0}
    return {"frame": frame, "kind": kind, "team_id": team_id, "number": number}  | {
        "confidence": 0.8, "side": 0, "track_no": 1, "identity": None, **place
    }  # fmt: skip


def _write_plays(api, video_id, plays: dict[str, list[dict]]) -> None:
    video = api.session.get(Video, video_id)
    path = plays_service.path(api.storage, video)
    path.write_text(json.dumps({key: {"touches": touches} for key, touches in plays.items()}))


def test_found_actions_fill_the_gaps_between_the_tags(api, match) -> None:
    client = api.client
    event_id, video_id, ours, theirs, rallies = match
    _write_plays(api, video_id, {
        rallies[0]: [
            _found(105, "serve", theirs), _found(135, "reception", ours, 1),
            _found(160, "set", ours, 2), _found(190, "attack", ours, 3),
            _found(196, "dig", theirs, None), _found(199, "set", "deleted team"),
        ],
        rallies[1]: [_found(410, "serve", ours, 4), _found(440, "reception", theirs, 9)],
    })  # fmt: skip
    client.patch(f"/api/rallies/{rallies[0]}", json={"point_team_id": ours})
    client.patch(f"/api/rallies/{rallies[1]}", json={"point_team_id": ours})

    listed = client.get(f"/api/videos/{video_id}/actions").json()
    assert [(a["frame_idx"], a["kind"], a["source"]) for a in listed] == [
        (105, "serve", "auto"), (135, "reception", "auto"), (160, "set", "auto"),
        (190, "attack", "auto"), (196, "dig", "auto"),
        (410, "ace", "auto"), (440, "reception", "auto"),
    ]  # fmt: skip
    assert listed[3]["speed_mps"] == 15.0
    rows, _ = _rows(client, event_id)
    # The attack was touched once more in vain; the serve was not answered at all.
    # DE: Der Angriff wurde noch einmal vergeblich berührt, der Aufschlag nicht beantwortet.
    assert (rows[(ours, 3)]["attack_points"], rows[(ours, 3)]["points"]) == (1, 1)
    assert (rows[(ours, 4)]["serves"], rows[(ours, 4)]["aces"]) == (1, 1)
    assert client.get(f"/api/events/{event_id}/actions").json()["auto"] == 7

    # The owner's word replaces what was found at that moment (DE: das Wort des Besitzers gilt).
    _tag(client, video_id, 192, "tip", ours, 8)
    _tag(client, video_id, 200, "serve", theirs, 6)  # the only serve of the rally, tagged late
    wrong = _tag(client, video_id, 161, "none", ours, 2)
    rows, _ = _rows(client, event_id)
    assert (ours, 2) not in rows and (ours, 3) not in rows
    assert (rows[(ours, 8)]["attacks"], rows[(ours, 8)]["tips"]) == (1, 1)
    assert rows[(theirs, 6)]["serves"] == 1 and (theirs, 5) not in rows
    client.delete(f"/api/actions/{wrong['id']}")
    assert _rows(client, event_id)[0][(ours, 2)]["sets"] == 1


def test_a_late_key_means_the_touch_before_it(api, match) -> None:
    client = api.client
    event_id, video_id, ours, theirs, rallies = match
    found = [
        _found(150, "set", ours, 2),
        _found(180, "attack", ours, 3),
        _found(190, "dig", theirs),
    ]
    _write_plays(api, video_id, {rallies[0]: found})
    _tag(client, video_id, 180 + int(2 * FPS), "attack", ours, 8)
    rows, _ = _rows(client, event_id)
    assert (rows[(ours, 8)]["attacks"], rows[(theirs, 5)]["digs"], rows[(ours, 2)]["sets"]) == (
        1,
        1,
        1,
    )
    assert (ours, 3) not in rows


def test_a_tag_replaces_its_own_touch_only(api, match) -> None:
    client = api.client
    event_id, video_id, ours, theirs, rallies = match
    _write_plays(api, video_id, {rallies[0]: [
        _found(150, "set", ours, 2), _found(170, "attack", ours, 3), _found(174, "block", theirs, 9)
    ]})  # fmt: skip

    def listed() -> list[tuple]:
        rows = client.get(f"/api/videos/{video_id}/actions").json()
        return [(a["frame_idx"], a["kind"], a["number"], a["source"]) for a in rows]

    block, set_ = (174, "block", 9, "auto"), (150, "set", 2, "auto")
    # Confirmed, a little late, very late (DE: bestätigt, etwas zu spät, sehr spät).
    for frame in (170, 176, 170 + int(1.0 * FPS)):
        tag = _tag(client, video_id, frame, "attack", ours, 3)
        # Before its block, however late the key (DE: vor dem Block, egal wie spät die Taste).
        assert listed() == [set_, (frame, "attack", 3, "manual"), block]
        client.delete(f"/api/actions/{tag['id']}")
    # The false block goes, the attack before it stays (DE: nur der falsche Block geht).
    wrong = _tag(client, video_id, 174, "none", theirs, 9)
    assert listed()[:2] == [set_, (170, "attack", 3, "auto")]
    client.delete(f"/api/actions/{wrong['id']}")
    # An attack the program missed leaves the block after it alone; a wrong team is corrected.
    # DE: Ein übersehener Angriff lässt den Block stehen; ein falsches Team wird korrigiert.
    _write_plays(api, video_id, {rallies[0]: [
        _found(174, "block", theirs, 9), _found(190, "dig", ours, 1)
    ]})  # fmt: skip
    _tag(client, video_id, 170, "attack", ours, 3)
    _tag(client, video_id, 191, "dig", theirs, 5)
    assert listed() == [(170, "attack", 3, "manual"), block, (191, "dig", 5, "manual")]


def test_nothing_is_touched_right_around_a_serve(api, match) -> None:
    event_id, video_id, ours, theirs, rallies = match
    _write_plays(api, video_id, {rallies[0]: [
        _found(127, "over", theirs), _found(155, "reception", theirs)
    ]})  # fmt: skip
    _tag(api.client, video_id, 127, "serve", ours, 8)
    rows = api.client.get(f"/api/videos/{video_id}/actions").json()
    assert [(a["frame_idx"], a["kind"]) for a in rows] == [(127, "serve"), (155, "reception")]
    # A serve tagged late leaves the reception alone (DE: späte Taste lässt die Annahme stehen).
    _write_plays(api, video_id, {rallies[0]: [
        _found(105, "serve", ours), _found(130, "reception", theirs)
    ]})  # fmt: skip
    rows = api.client.get(f"/api/videos/{video_id}/actions").json()
    assert [(a["frame_idx"], a["kind"]) for a in rows] == [(127, "serve"), (130, "reception")]


def test_confirmed_actions_stay_on_the_attack_map(api, match) -> None:
    client = api.client
    event_id, video_id, ours, theirs, rallies = match
    _write_plays(api, video_id, {
        rallies[0]: [
            _found(105, "serve", theirs) | {"side": 1, "x_m": 2.0, "y_m": 18.5},
            _found(135, "reception", ours, 1) | {"x_m": 5.0, "y_m": 3.0},
            _found(165, "set", ours, 2) | {"x_m": 6.0, "y_m": 8.0},
            _found(195, "attack", ours, 3) | {"x_m": 1.0, "y_m": 8.5},
        ],
        rallies[1]: [_found(410, "serve", ours, 4)],
    })  # fmt: skip
    url = f"/api/events/{event_id}/shots"
    before = client.get(url).json()
    assert [s["kind"] for s in before["shots"]] == ["serve", "attack", "serve"]
    assert [r["quality"] for r in before["receptions"]] == [3]
    # The owner names other players: the places stay those of the found touches.
    # DE: Der Besitzer nennt andere Spieler: die Orte bleiben die der gefundenen Berührungen.
    _tag(client, video_id, 100, "serve", theirs, 9)
    _tag(client, video_id, 170, "set", ours, 12)
    _tag(client, video_id, 193, "tip", ours, 8)
    after = client.get(url).json()
    assert [(s["number"], s["source"]) for s in after["shots"][:2]] == [
        (9, "manual"),
        (8, "manual"),
    ]
    for old, new in zip(before["shots"][:2], after["shots"], strict=False):
        assert (old["from"], old["to"]) == (new["from"], new["to"])
        assert new["from"] is not None
    assert after["receptions"][0]["quality"] == 3

    assert len(client.get(url, params={"set_no": 2}).json()["shots"]) == 1
    only = client.get(url, params={"rally_id": rallies[0]}).json()
    assert {s["rally_id"] for s in only["shots"]} == {rallies[0]}
    assert client.get("/api/events/nope/shots").status_code == 404
