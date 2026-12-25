"""Doubtful rallies: which are asked, what an answer changes, taking it back (SPEC §5.9g).

DE: Unsichere Ballwechsel: welche gefragt werden, was eine Antwort ändert, Zurücknehmen.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from volleytrack.db.models import ActionTag, Job, Rally, RallyReview, User, Video
from volleytrack.services import plays as plays_service
from volleytrack.services.rallies import populate_rallies

FPS = 25.0


def _touch(frame, kind, team_id, number=5, confidence=0.9) -> dict:
    return {
        "frame": frame, "kind": kind, "team_id": team_id, "number": number,
        "confidence": confidence, "x_m": 4.0, "y_m": 8.0, "z_m": 2.5, "speed_mps": 15.0,
        "side": 0,
    }  # fmt: skip


@pytest.fixture
def match(api, sample_video):
    """Five found rallies: sure, open, contradictory, landing alone, unsure attack."""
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
    video.fps, video.duration_s = FPS, 100.0
    winners = [
        (ours, "both", 0.95, 0.9),
        (None, None, 0.0, 0.9),
        (theirs, "next_serve", 0.4, 0.9),
        (ours, "landing", 0.6, 0.9),
        (ours, "both", 0.95, 0.4),
    ]
    rallies, plays = [], {}
    for k, (team_id, by, confidence, attack) in enumerate(winners):
        start = 100 + 400 * k
        rally = Rally(
            video_id=video_id, frame_start=start, frame_end=start + 100, source="auto",
            point_team_id=team_id, point_source="auto" if team_id else None,
        )  # fmt: skip
        session.add(rally)
        session.flush()
        rallies.append(rally.id)
        plays[rally.id] = {
            "touches": [
                _touch(start + 5, "serve", theirs, 3),
                _touch(start + 40, "reception", ours, 1, 0.3),
                _touch(start + 90, "attack", ours, 7, attack),
            ],
            "ending": {"frame": start + 99, "result": "in", "seen": True},
            "winner": {"team_id": team_id, "by": by, "confidence": confidence},
        }
    session.commit()
    plays_service.path(api.storage, video).write_text(json.dumps(plays))
    return SimpleNamespace(event=event_id, video=video_id, ours=ours, theirs=theirs, ids=rallies)


def _review(api, match) -> dict:
    api.session.expire_all()
    return api.client.get(f"/api/events/{match.event}/review").json()


def _answer(api, rally_id, status=200, **body):
    response = api.client.put(f"/api/rallies/{rally_id}/review", json=body)
    assert response.status_code == status, response.text


def _actions(api, match, rally_id) -> list[tuple]:
    listed = api.client.get(f"/api/videos/{match.video}/actions").json()
    return [
        (a["kind"], a["number"], a["source"], a["x_m"]) for a in listed if a["rally_id"] == rally_id
    ]


def test_only_doubtful_rallies_are_asked(api, match) -> None:
    data = _review(api, match)
    assert (data["rallies"], data["reviewed"]) == (5, 0)
    # The weak reception alone is no reason (DE: die unsichere Annahme allein ist kein Grund).
    assert [(r["no"], r["reasons"]) for r in data["doubtful"]] == [
        (2, ["no_winner"]), (3, ["conflict"]), (4, ["winner"]), (5, ["action"]),
    ]  # fmt: skip
    # A winner entered in the list of rallies settles it too.
    api.client.patch(f"/api/rallies/{match.ids[1]}", json={"point_team_id": match.theirs})
    assert [r["no"] for r in _review(api, match)["doubtful"]] == [3, 4, 5]


def test_one_click_names_the_winner_and_leaves_the_actions_open(api, match) -> None:
    rally = match.ids[2]
    _answer(api, rally, verdict="point", point_team_id=match.ours)
    data = _review(api, match)
    assert (data["reviewed"], [r["no"] for r in data["doubtful"]]) == (1, [2, 4, 5])
    stored = api.session.get(Rally, rally)
    assert (stored.point_team_id, stored.point_source) == (match.ours, "manual")
    assert {source for _, _, source, _ in _actions(api, match, rally)} == {"auto"}
    # What the program had said stays next to the answer, to learn from.
    # DE: Was das Programm gesagt hatte, bleibt als Lernbeispiel neben der Antwort.
    review = api.session.scalar(select(RallyReview))
    assert review.found["point_team_id"] == match.theirs
    assert review.found["reasons"] == ["conflict"]
    assert len(review.found["play"]["touches"]) == 3

    # Clearing the point opens the question again; the next answer keeps the first version.
    api.client.patch(f"/api/rallies/{rally}", json={"point_team_id": None})
    assert 3 in [r["no"] for r in _review(api, match)["doubtful"]]
    _answer(api, rally, verdict="no_point")
    api.session.expire_all()
    review = api.session.scalar(select(RallyReview))
    assert (review.verdict, review.found["point_team_id"]) == ("no_point", match.theirs)


def test_all_right_keeps_the_actions_with_their_place(api, match) -> None:
    rally = match.ids[4]
    # One wrong action is taken out first (DE: eine falsche Aktion wird vorher entfernt).
    api.client.post(
        f"/api/videos/{match.video}/actions",
        json={"frame_idx": 1740, "kind": "none", "team_id": match.ours, "number": 1},
    )
    _answer(api, rally, verdict="point", point_team_id=match.ours, actions_checked=True)
    kept = [
        ("serve", 3, "manual", 4.0), ("none", 1, "manual", 4.0), ("attack", 7, "manual", 4.0),
    ]  # fmt: skip
    assert _actions(api, match, rally) == kept
    # Another run sees one touch more: the confirmed list does not grow.
    # DE: Ein weiterer Lauf sieht eine Berührung mehr: die bestätigte Liste wächst nicht.
    path = plays_service.path(api.storage, api.session.get(Video, match.video))
    plays = json.loads(path.read_text())
    plays[rally]["touches"].insert(2, _touch(1765, "set", match.ours, 2))
    path.write_text(json.dumps(plays))
    assert _actions(api, match, rally) == kept

    assert api.client.delete(f"/api/rallies/{rally}/review").status_code == 204
    assert _review(api, match)["doubtful"][-1]["reasons"] == ["action"]
    sources = [(kind, source) for kind, _, source, _ in _actions(api, match, rally)]
    assert sources == [
        ("serve", "auto"), ("none", "manual"), ("set", "auto"), ("attack", "auto"),
    ]  # fmt: skip
    assert api.client.delete(f"/api/rallies/{rally}/review").status_code == 404


def test_an_ace_is_kept_as_an_ace(api, match) -> None:
    rally = match.ids[1]
    path = plays_service.path(api.storage, api.session.get(Video, match.video))
    plays = json.loads(path.read_text())
    del plays[rally]["touches"][1:]
    path.write_text(json.dumps(plays))
    _answer(api, rally, verdict="point", point_team_id=match.theirs, actions_checked=True)
    assert _actions(api, match, rally) == [("ace", 3, "manual", 4.0)]


def test_taking_back_a_second_answer_keeps_the_first(api, match) -> None:
    """The score check may ask about a rally answered before (SPEC §5.8d).

    DE: Der Abgleich mit dem Spielstand kann nach einem erledigten Ballwechsel fragen.
    """
    rally = match.ids[1]
    _answer(api, rally, verdict="point", point_team_id=match.ours, actions_checked=True)
    first = _actions(api, match, rally)
    rows = api.session.scalars(select(Rally).where(Rally.id == rally))
    row = rows.one()
    for answer in (
        {"verdict": "point", "point_team_id": match.theirs},
        {"verdict": "not_rally"},
    ):
        _answer(api, rally, **answer)
    assert row.deleted
    for team, deleted in ((match.theirs, False), (match.ours, False)):
        assert api.client.delete(f"/api/rallies/{rally}/review").status_code == 204
        api.session.refresh(row)
        assert (row.point_team_id, row.deleted) == (team, deleted)
        assert _actions(api, match, rally) == first
    assert api.client.delete(f"/api/rallies/{rally}/review").status_code == 204
    api.session.refresh(row)
    assert row.point_source != "manual"


def test_nobodys_point_and_no_rally(api, match) -> None:
    replayed, none = match.ids[1], match.ids[2]
    _answer(api, replayed, verdict="no_point")
    _answer(api, none, verdict="not_rally")
    data = _review(api, match)
    assert (data["rallies"], data["reviewed"]) == (4, 1)
    assert [r["id"] for r in data["doubtful"]] == match.ids[3:]
    totals = api.client.get(f"/api/events/{match.event}/actions").json()
    assert totals["unknown_points"] == 0
    score = api.client.get(f"/api/events/{match.event}/score").json()
    assert all(s["missing_points"] == 0 for r in score["rotations"] for s in r["sets"])

    # A new detection on the same spots brings nothing back and loses nothing.
    # DE: Eine neue Erkennung an denselben Stellen bringt nichts zurück und verliert nichts.
    spans = [SimpleNamespace(frame_start=100 + 400 * k, frame_end=210 + 400 * k) for k in range(5)]
    populate_rallies(api.session, api.session.get(Video, match.video), spans)
    assert api.session.get(Rally, none).deleted
    assert api.session.get(Rally, replayed).frame_end == 610
    assert api.client.delete(f"/api/rallies/{none}/review").status_code == 204
    assert not api.session.get(Rally, none).deleted


def test_no_rally_and_its_undo_bring_the_statistics_in_line(api, match) -> None:
    video = api.session.get(Video, match.video)
    api.storage.path_for(f"{video.storage_dir}/positions.parquet").write_bytes(b"")

    def waiting() -> list[Job]:
        jobs = select(Job).where(Job.kind == "stats", Job.status == "queued")
        return list(api.session.scalars(jobs))

    _answer(api, match.ids[1], verdict="no_point")
    assert not waiting()  # a point winner is read, not computed
    _answer(api, match.ids[2], verdict="not_rally")
    assert len(waiting()) == 1
    waiting()[0].status = "done"
    api.session.commit()
    assert api.client.delete(f"/api/rallies/{match.ids[2]}/review").status_code == 204
    assert len(waiting()) == 1


def test_bad_answers_other_owners_and_deleted_videos(api, match) -> None:
    client, session = api.client, api.session
    rally = match.ids[1]
    _answer(api, rally, 422, verdict="point")
    _answer(api, rally, 422, verdict="no_point", point_team_id=match.ours)
    _answer(api, rally, 422, verdict="point", point_team_id="nope")
    _answer(api, rally, 422, verdict="maybe")
    _answer(api, "nope", 404, verdict="no_point")
    assert client.get("/api/events/nope/review").status_code == 404

    _answer(api, rally, verdict="point", point_team_id=match.ours, actions_checked=True)
    other = session.scalar(select(User).where(User.username == "other"))
    review = session.scalar(select(RallyReview))
    review.owner_id = other.id
    session.commit()
    assert client.delete(f"/api/rallies/{rally}/review").status_code == 404

    session.get(Video, match.video).media_deleted = True
    session.commit()
    assert _review(api, match)["doubtful"] == []
    client.delete(f"/api/videos/{match.video}")
    assert not session.scalars(select(RallyReview)).all()
    assert not session.scalars(select(ActionTag)).all()
