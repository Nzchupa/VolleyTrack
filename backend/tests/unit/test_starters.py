"""Suggested players at the start of a set (SPEC §5.6d): the window, the players, the job.

DE: Vorgeschlagene Spieler am Satzbeginn: das Stück Video, die Spieler, der Job.
"""

from __future__ import annotations

from datetime import date

import av
import numpy as np
import pytest
from sqlalchemy import select

from volleytrack.cv.appearance import LOOK_DIMS, Looks, TrackLook, write_looks
from volleytrack.cv.detect import Detections
from volleytrack.cv.geometry import COURT_POINTS, estimate_homography, project_points
from volleytrack.cv.rows import Rows
from volleytrack.cv.starters import cut_window, find_starters, window_frames
from volleytrack.cv.track import _SCHEMA
from volleytrack.db.models import Calibration, Event, Job, Lineup, Player, Team, User, Video
from volleytrack.services import jobs as jobs_service
from volleytrack.services import starters as starters_service
from volleytrack.worker import processor as processor_module

FPS = 25.0
# Picture of the court from behind the near end line.
# DE: Bild des Felds von hinter der vorderen Grundlinie.
IMAGE = {
    "corner_bl": (300, 1000),
    "corner_br": (1620, 1000),
    "corner_tr": (1320, 520),
    "corner_tl": (600, 520),
}
COURT = estimate_homography(list(IMAGE.values()), [COURT_POINTS[name] for name in IMAGE])
NEAR = [(1.5, 2.0), (4.5, 2.0), (7.5, 2.0), (1.5, 7.0), (4.5, 7.0), (7.5, 7.0)]
FAR = [(x, 18.0 - y) for x, y in NEAR]


def tracks(places: dict[int, tuple[float, float]], first: int = 0, last: int = 99) -> Rows:
    """People standing still at court places (track number → metres)."""
    feet = project_points(np.linalg.inv(COURT), list(places.values()))
    return Rows.of(
        [
            {
                "frame_idx": frame,
                "t_s": frame / FPS,
                "track_no": no,
                "x1": x - 20.0,
                "y1": y - 90.0,
                "x2": x + 20.0,
                "y2": float(y),
                "conf": 0.9,
            }
            for frame in range(first, last + 1)
            for no, (x, y) in zip(places, feet.tolist(), strict=True)
        ]
    )


def look(who: int, numbers: dict[int, float] | None = None) -> TrackLook:
    vector = np.zeros(LOOK_DIMS, dtype=np.float32)
    vector[who] = 1.0
    return TrackLook(vector, 20.0, numbers or {})


def everybody() -> dict[int, tuple[float, float]]:
    return dict(enumerate([*NEAR, *FAR], start=1))


def test_window_stays_inside_the_video() -> None:
    assert window_frames(1000, 25.0, 100_000) == (1000 - 375, 1000 + 1500)
    assert window_frames(10, 25.0, 300) == (0, 299)


def test_cut_window_keeps_the_frame_numbers(tmp_path, make_video) -> None:
    source = make_video(tmp_path / "long.mp4", frames=700)
    start = cut_window(source, tmp_path / "cut.mp4", 400, 450, fps=FPS)

    def frames(path) -> list[np.ndarray]:
        with av.open(str(path)) as container:
            return [f.to_ndarray(format="gray") for f in container.decode(video=0)]

    whole, cut = frames(source), frames(tmp_path / "cut.mp4")
    assert 0 < start <= 400
    assert start + len(cut) > 450
    for frame in (400, 425, 450):
        assert np.array_equal(cut[frame - start], whole[frame])


def test_everybody_on_court_is_found_with_the_number_read() -> None:
    looks = {no: look(no, {no + 3: 5.0}) for no in everybody()}
    looks[2] = look(2, {17: 1.5, 4: 0.4})  # read once or twice
    looks[3] = look(3)
    looks[4] = look(4, {8: 1.0, 9: 0.9, 11: 0.9})  # no idea
    found = find_starters(tracks(everybody()), looks, COURT, frame_idx=50, fps=FPS)

    assert [s.side for s in found] == ["near"] * 6 + ["far"] * 6
    by_place = {}
    for starter in found:
        x_m, y_m = project_points(COURT, [(starter.x_px, starter.y_px)])[0]
        by_place[round(float(x_m), 1), round(float(y_m), 1)] = starter
    assert set(by_place) == set(everybody().values())
    one, two, three, four = (by_place[place] for place in NEAR[:4])
    assert (one.number, one.sure) == (4, True)
    assert (two.number, two.sure) == (17, False)
    assert (three.number, three.sure) == (None, False)
    assert (four.number, four.sure) == (None, False)


def test_number_read_after_the_frame_counts_and_belongs_to_one_player() -> None:
    # Player 1 turns their back only later, on another track; player 2 was misread as 4 once.
    # DE: Spieler 1 dreht sich erst später um, auf einem anderen Track.
    places = {no: xy for no, xy in everybody().items() if no != 1}
    rows = Rows.concat(
        [tracks(places), tracks({1: NEAR[0]}, 0, 60), tracks({21: NEAR[0]}, 75, 99)],
        tracks(places).names,
    )
    looks = {no: look(no) for no in everybody()}
    looks[21] = look(1, {4: 6.0})
    looks[2] = look(2, {4: 1.3})
    found = find_starters(rows, looks, COURT, frame_idx=30, fps=FPS)
    assert len(found) == 12
    assert [s.number for s in found].count(4) == 1
    owner = next(s for s in found if s.number == 4)
    assert not owner.sure  # nobody read it on the frame's own track
    x_m, _ = project_points(COURT, [(owner.x_px, owner.y_px)])[0]
    assert x_m == pytest.approx(NEAR[0][0], abs=0.05)


def test_somebody_the_grouping_leaves_out_is_still_offered() -> None:
    # A second track claims the same number at the same time (a mix-up elsewhere).
    # DE: Ein zweiter Track trägt gleichzeitig dieselbe Nummer (anderswo verwechselt).
    names = tracks({1: NEAR[0]}).names
    rows = Rows.concat([tracks(everybody(), 0, 60), tracks({40: (6.0, 4.0)}, 20, 99)], names)
    looks = {no: look(no) for no in everybody()}
    looks[1], looks[40] = look(1, {11: 9.0}), look(1, {11: 30.0})
    found = find_starters(rows, looks, COURT, frame_idx=5, fps=FPS)
    assert len(found) == 12
    assert [s.number for s in found if s.side == "near"].count(11) == 1


def test_at_most_six_a_side_and_those_on_the_court_first() -> None:
    places = {**everybody(), 30: (4.5, -4.0)}  # a team mate waiting behind the line
    found = find_starters(
        tracks(places), {no: look(no) for no in places}, COURT, frame_idx=50, fps=FPS
    )
    assert len(found) == 12
    assert all(project_points(COURT, [(s.x_px, s.y_px)])[0][1] > 0 for s in found)


# --- service, API and worker job ---------------------------------------------------------


@pytest.fixture
def match(api, make_video, tmp_path):
    """A calibrated match with two teams and a 4 s proxy, not processed yet."""
    db = api.session
    user = db.scalar(select(User).where(User.username == "local"))
    ours = Team(owner_id=user.id, name="Ours", is_mine=True)
    guests = Team(owner_id=user.id, name="Guests")
    db.add_all([ours, guests])
    db.flush()
    event = Event(owner_id=user.id, title="m", team_a_id=ours.id, team_b_id=guests.id)
    db.add(event)
    db.flush()
    video = Video(
        owner_id=user.id,
        event_id=event.id,
        original_filename="a.mp4",
        storage_dir="v",
        fps=FPS,
        duration_s=4.0,
        width=1920,
        height=1080,
        status="calibrated",
    )
    db.add(video)
    db.flush()
    db.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={name: list(xy) for name, xy in IMAGE.items()},
            homography=COURT.tolist(),
            reprojection_error_px=0.0,
            visible_polygon=[],
            near_side_team_id=ours.id,
        )
    )
    db.commit()
    proxy = api.storage.path_for("v/proxy.mp4")
    proxy.parent.mkdir(parents=True, exist_ok=True)
    make_video(proxy, frames=100)
    api.user, api.video, api.ours, api.guests = user, video, ours, guests
    api.url = f"/api/videos/{video.id}/anchors/50/suggestions"
    return api


class StandingPeople:
    """Detector that sees twelve people standing on the court."""

    def __init__(self, **_kwargs) -> None:
        feet = project_points(np.linalg.inv(COURT), [*NEAR, *FAR])
        self.boxes = np.array([[x - 20, y - 90, x + 20, y, 0.9] for x, y in feet], np.float32)

    def detect(self, frames):
        return [Detections(boxes=self.boxes.copy()) for _ in frames]


def run_job(match) -> Job:
    job = jobs_service.claim_next_job(match.session)
    assert job is not None
    processor_module.LocalGPUProcessor(match.storage).process(match.session, job)
    match.session.refresh(job)
    return job


def test_search_job_finds_the_players_of_an_unprocessed_video(match, monkeypatch) -> None:
    monkeypatch.setattr(processor_module, "UltralyticsDetector", StandingPeople)
    assert match.client.get(match.url).json()["status"] == "none"
    assert match.client.post(match.url).json()["status"] == "queued"
    assert match.client.post(match.url).json()["status"] == "queued"
    assert match.session.scalars(select(Job)).all().__len__() == 1

    job = run_job(match)
    assert (job.status, job.error) == ("done", None)
    assert job.stage == "12 players found"
    body = match.client.get(match.url).json()
    assert body["status"] == "ready"
    assert sorted(p["side"] for p in body["players"]) == ["far"] * 6 + ["near"] * 6
    assert not match.storage.exists("v/starters_work")
    # Only a suggestion: nothing was marked and the video is as it was.
    # DE: Nur ein Vorschlag: nichts wurde markiert, das Video ist unverändert.
    assert match.client.get(f"/api/videos/{match.video.id}/anchors").json() == []
    match.session.refresh(match.video)
    assert match.video.status == "calibrated"


def test_failed_search_is_reported_and_leaves_the_video_alone(match, monkeypatch) -> None:
    def broken(**_kwargs):
        raise RuntimeError("no GPU")

    monkeypatch.setattr(processor_module, "UltralyticsDetector", broken)
    match.client.post(match.url)
    jobs_service.enqueue_process(match.session, match.user, match.video.id, "fast")
    assert run_job(match).kind == "starters"  # the owner waits for it, so it goes first
    body = match.client.get(match.url).json()
    assert (body["status"], body["error"]) == ("failed", "no GPU")
    match.session.refresh(match.video)
    assert match.video.status == "calibrated"
    chain = match.session.scalars(select(Job).where(Job.kind != "starters")).all()
    assert {job.status for job in chain} == {"queued"}
    assert match.client.post(match.url).json()["status"] == "queued"


def test_processed_video_answers_at_once(match) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    rows = [{**row, "kp": None} for row in tracks(everybody())]
    pq.write_table(
        pa.Table.from_pylist(rows, schema=_SCHEMA), match.storage.path_for("v/tracks_raw.parquet")
    )
    frames = np.repeat(np.arange(0, 96, 6), 12)
    nos = np.tile(np.arange(1, 13), 16)
    write_looks(
        Looks(
            frame_idx=frames,
            track_no=nos,
            look=np.eye(LOOK_DIMS, dtype=np.float32)[nos],
            weight=np.ones(len(nos), np.float32),
            number=np.where(nos == 5, 21, 0),
            chance=np.where(nos == 5, 0.95, 0.0),
        ),
        match.storage.path_for("v/looks.parquet"),
    )
    body = match.client.post(match.url).json()
    assert body["status"] == "ready"
    assert len(body["players"]) == 12
    assert [(p["side"], p["number"], p["sure"]) for p in body["players"] if p["number"]] == [
        ("near", 21, True)
    ]
    assert match.session.scalars(select(Job)).all() == []


def test_known_numbers_come_from_the_latest_lineup_then_from_the_team(match) -> None:
    db, user = match.session, match.user

    def lineup(day: int, zones: dict, libero: int | None = None) -> None:
        event = Event(owner_id=user.id, title=str(day), date=date(2026, 12, day))
        db.add(event)
        db.flush()
        video = Video(
            owner_id=user.id, event_id=event.id, original_filename="b", storage_dir=str(day)
        )
        db.add(video)
        db.flush()
        db.add(
            Lineup(
                owner_id=user.id,
                video_id=video.id,
                team_id=match.ours.id,
                from_frame=0,
                zones=zones,
                libero=libero,
            )
        )

    lineup(1, {"1": 5, "2": 30})
    lineup(8, {"2": 9, "1": 7}, libero=2)
    db.add_all(Player(owner_id=user.id, team_id=match.ours.id, number=n) for n in (44, 7, 12))
    db.commit()
    known = match.client.get(match.url).json()["known_numbers"]
    assert known[match.ours.id] == [7, 9, 2, 5, 30, 12, 44]
    assert known[match.guests.id] == []


def test_needs_a_calibration_and_the_owner(match) -> None:
    other = match.session.scalar(select(User).where(User.username == "other"))
    args = (match.storage, match.video.id, 50)
    assert starters_service.get_suggestions(match.session, other, *args) is None
    assert starters_service.request_suggestions(match.session, other, *args) is None
    assert match.client.post(match.url.replace("/50/", "/5000/")).status_code == 409
    match.session.delete(match.session.scalar(select(Calibration)))
    match.session.commit()
    assert match.client.post(match.url).status_code == 409
