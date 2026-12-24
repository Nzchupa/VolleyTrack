"""Tests for the worker job loop (claim, stuck recovery, cancel/retry).

DE: Tests für den Worker-Job-Loop (Claim, Stuck-Recovery, Cancel/Retry).
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from volleytrack.db.models import Base, Event, Job, User, Video
from volleytrack.services import jobs as jobs_service
from volleytrack.worker.loop import run_worker


class FakeProcessor:
    def __init__(self) -> None:
        self.processed: list[str] = []

    def maintain(self, db) -> None:
        pass

    def process(self, db, job) -> None:
        self.processed.append(job.kind)
        job.status = "done"
        db.commit()


@pytest.fixture
def factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'w.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    make_session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    session = make_session()
    user = User(username="local", role="admin")
    session.add(user)
    session.commit()
    event = Event(owner_id=user.id, kind="match", title="e")
    session.add(event)
    session.commit()
    video = Video(owner_id=user.id, event_id=event.id, original_filename="x.mp4", storage_dir="x")
    session.add(video)
    session.commit()
    session.close()
    return make_session


def _add_job(factory, kind: str, status: str = "queued") -> str:
    session = factory()
    video = session.scalar(select(Video))
    job = Job(owner_id=video.owner_id, video_id=video.id, kind=kind, status=status)
    session.add(job)
    session.commit()
    job_id = job.id
    session.close()
    return job_id


def test_run_worker_processes_oldest_job_once(factory) -> None:
    _add_job(factory, "detect")
    _add_job(factory, "track")

    processor = FakeProcessor()
    run_worker(processor, once=True, session_factory=factory)
    assert processor.processed == ["detect"]


def test_recover_stuck_jobs(factory) -> None:
    job_id = _add_job(factory, "detect", status="running")

    session = factory()
    assert jobs_service.recover_stuck_jobs(session) == 1
    assert session.get(Job, job_id).status == "queued"
    session.close()


def test_cancel_and_retry_job(factory) -> None:
    job_id = _add_job(factory, "detect")

    session = factory()
    assert (
        jobs_service.cancel_job(session, session.scalar(select(User)), job_id).status == "cancelled"
    )
    assert jobs_service.retry_job(session, session.scalar(select(User)), job_id).status == "queued"
    session.close()


def test_chain_ordering(factory) -> None:
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    session.close()

    session = factory()
    first = jobs_service.claim_next_job(session)
    assert first.kind == "detect"
    assert jobs_service.claim_next_job(session) is None  # ball not ready until detect done

    first.status = "done"
    session.commit()
    second = jobs_service.claim_next_job(session)
    assert second.kind == "ball"
    assert jobs_service.claim_next_job(session) is None  # track waits for ball
    second.status = "done"
    session.commit()
    assert jobs_service.claim_next_job(session).kind == "track"
    session.close()


def test_a_correction_does_not_wait_for_the_other_videos_of_a_match(factory) -> None:
    session = factory()
    video = session.scalar(select(Video))
    other = Video(
        owner_id=video.owner_id, event_id=video.event_id, original_filename="b.mp4", storage_dir="b"
    )
    session.add(other)
    session.commit()
    user = session.scalar(select(User))
    jobs_service.enqueue_process(session, user, other.id, "balanced")
    session.add(Job(owner_id=user.id, video_id=video.id, kind="stats", status="queued"))
    session.commit()
    # The later statistics of the video that is done first, not those of the waiting one.
    # DE: Zuerst die spätere Statistik des fertigen Videos, nicht die des wartenden.
    first, second = (jobs_service.claim_next_job(session) for _ in range(2))
    assert (first.kind, first.video_id) == ("stats", video.id)
    assert (second.kind, second.video_id) == ("detect", other.id)
    session.close()


def test_proxy_jobs_preferred(factory) -> None:
    session = factory()
    video = session.scalar(select(Video))
    session.add(Job(owner_id=video.owner_id, video_id=video.id, kind="proxy", status="queued"))
    session.add(Job(owner_id=video.owner_id, video_id=video.id, kind="detect", status="queued"))
    session.commit()
    session.close()

    session = factory()
    job = jobs_service.claim_next_job(session)
    assert job.kind == "proxy"
    session.close()


def test_failure_cancels_downstream_and_retry(factory) -> None:
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    session.close()

    session = factory()
    user = session.scalar(select(User))
    detect = session.scalar(select(Job).where(Job.kind == "detect"))
    detect.status = "failed"
    jobs_service.cancel_downstream(session, detect)
    session.commit()

    track = session.scalar(select(Job).where(Job.kind == "track"))
    assert track.status == "cancelled"
    assert track.error == "upstream failed"

    jobs_service.retry_job(session, user, detect.id)
    session.refresh(track)
    assert track.status == "queued"
    session.close()


@pytest.mark.parametrize(
    ("frames", "boxes", "status", "text"),
    [
        (0, 0, "failed", "no frames"),
        (120, 0, "failed", "no people"),
        (120, 900, "done", "120 frames"),
    ],
)
def test_detect_job_status_reflects_result(
    factory, tmp_path, monkeypatch, frames, boxes, status, text
) -> None:
    # Regression: a detect pass that produced nothing showed "done" with
    # "0 frames @ 0.0 fps" and only the track job failed afterwards.
    # DE: Regression: ein leerer Erkennungslauf wurde als „done“ angezeigt.
    from volleytrack.core.storage import LocalStorage
    from volleytrack.cv.detect import DetectionSummary
    from volleytrack.worker import processor as processor_module

    monkeypatch.setattr(processor_module, "UltralyticsDetector", lambda **_: object())
    monkeypatch.setattr(
        processor_module,
        "detect_video",
        lambda *a, **k: DetectionSummary(
            frames_processed=frames, total_frames=3000, detections=boxes, elapsed_s=1.0
        ),
    )
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    detect = session.scalar(select(Job).where(Job.kind == "detect"))
    detect.status = "running"
    session.commit()

    processor_module.LocalGPUProcessor(LocalStorage(tmp_path / "storage")).process(session, detect)

    session.close()

    # Fresh session: the stored state is what the queue shows.
    # DE: Neue Session: der gespeicherte Zustand ist das, was die Warteschlange zeigt.
    session = factory()
    detect = session.scalar(select(Job).where(Job.kind == "detect"))
    track = session.scalar(select(Job).where(Job.kind == "track"))
    video = session.scalar(select(Video))
    assert detect.status == status
    assert detect.finished_at is not None
    if status == "failed":
        assert text in detect.error
        assert track.status == "cancelled"
        assert video.status == "failed"
    else:
        assert text in detect.stage
        assert track.status == "queued"
    session.close()


def _write_positions(path) -> None:
    """2 s idle, 6 s of play, 3 s idle; track 1 (server) behind the end line at the start."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from volleytrack.cv.postprocess import POSITIONS_SCHEMA

    rows = []
    for f in range(11 * 25):
        active = 50 <= f < 200
        for track in range(1, 7):
            server = track == 1 and f < 60
            rows.append(
                {
                    "frame_idx": f,
                    "t_s": f / 25.0,
                    "track_id": str(track),
                    "x_m": float(track),
                    "y_m": -1.0 if server else 5.0,
                    "speed_mps": 3.0 if active else 0.0,
                    "visible": True,
                    "interpolated": False,
                }
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=POSITIONS_SCHEMA), path)


@pytest.mark.parametrize("kind", ["match", "training"])
def test_stats_job_rallies_and_serving_team(factory, tmp_path, kind) -> None:
    from volleytrack.core.storage import LocalStorage
    from volleytrack.db.models import Rally, Team, Track
    from volleytrack.worker.processor import LocalGPUProcessor

    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    session.scalar(select(Event)).kind = kind
    video.fps = 25.0
    team = Team(owner_id=user.id, name="A", color_primary="#22C55E")
    session.add(team)
    session.flush()
    session.add(Track(video_id=video.id, track_no=1, frame_from=0, frame_to=274, team_id=team.id))
    session.add(Rally(video_id=video.id, frame_start=230, frame_end=260, source="manual"))
    job = Job(owner_id=user.id, video_id=video.id, kind="stats", status="running")
    session.add(job)
    session.commit()
    _write_positions(storage.path_for(f"{video.storage_dir}/positions.parquet"))

    LocalGPUProcessor(storage).process(session, job)
    session.close()

    session = factory()
    assert session.scalar(select(Job).where(Job.kind == "stats")).status == "done"
    rallies = session.scalars(select(Rally).order_by(Rally.frame_start)).all()
    sources = [r.source for r in rallies]
    if kind == "training":
        assert sources == ["manual"]
    else:
        assert sources == ["auto", "manual"]
        assert rallies[0].serving_team_id == team.id
    stats = json.loads(storage.path_for(f"{video.storage_dir}/stats.json").read_text())
    assert [r["source"] for r in stats["rallies"]] == sources
    session.close()


@pytest.mark.parametrize("action", ["cancel", "delete"])
def test_detect_stops_when_job_cancelled_or_video_deleted(
    factory, tmp_path, monkeypatch, action
) -> None:
    # Regression: cancelling a running job only changed the row; detection kept the
    # GPU busy until the end. Deleting the video crashed the worker on commit.
    # DE: Regression: Abbruch stoppte die Erkennung nicht; Löschen ließ den Worker abstürzen.
    from volleytrack.core.storage import LocalStorage
    from volleytrack.cv.detect import DetectionSummary
    from volleytrack.services import videos as videos_service
    from volleytrack.worker import processor as processor_module

    storage = LocalStorage(tmp_path / "storage")
    calls: list[int] = []

    def fake_detect(*_args, progress_callback, **_kwargs):
        other = factory()  # the API acts in its own session
        if action == "cancel":
            job_row = other.scalar(select(Job).where(Job.kind == "detect"))
            jobs_service.cancel_job(other, other.scalar(select(User)), job_row.id)
        else:
            videos_service.remove_video(other, storage, other.scalar(select(Video)))
            other.commit()
        other.close()
        for frame in range(1, 4):
            calls.append(frame)
            progress_callback(frame, 3)
        return DetectionSummary(frames_processed=3, total_frames=3, detections=3, elapsed_s=1.0)

    monkeypatch.setattr(processor_module, "UltralyticsDetector", lambda **_: object())
    monkeypatch.setattr(processor_module, "detect_video", fake_detect)
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    detect = session.scalar(select(Job).where(Job.kind == "detect"))
    detect.status = "running"
    session.commit()

    processor_module.LocalGPUProcessor(storage).process(session, detect)  # must not raise
    session.close()

    assert calls == [1]  # stopped at the first progress check
    session = factory()
    if action == "cancel":
        statuses = {j.kind: j.status for j in session.scalars(select(Job))}
        assert statuses["detect"] == "cancelled"
        assert statuses["track"] == "cancelled"
    else:
        assert session.scalars(select(Job)).all() == []
    session.close()


def test_run_worker_survives_a_crashing_processor(factory) -> None:
    class Boom:
        def process(self, db, job) -> None:
            raise RuntimeError("boom")

    _add_job(factory, "detect")
    run_worker(Boom(), once=True, session_factory=factory)  # must not raise


def test_job_row_deleted_during_run_does_not_crash(factory, tmp_path, monkeypatch) -> None:
    # Regression (worker log): the job row vanished during a run; the commit raised
    # StaleDataError and the handler then read job.id → PendingRollbackError.
    # DE: Regression: Job-Zeile während des Laufs gelöscht → PendingRollbackError.
    from volleytrack.core.storage import LocalStorage
    from volleytrack.worker import processor as processor_module

    def handler(self, db, job, video):
        other = factory()
        other.query(Job).filter(Job.id == job.id).delete()
        other.commit()
        other.close()
        job.stage = "still working"  # pending change that hits the deleted row

    monkeypatch.setattr(processor_module.LocalGPUProcessor, "_process_proxy", handler)
    job_id = _add_job(factory, "proxy", status="running")
    session = factory()
    job = session.get(Job, job_id)
    processor_module.LocalGPUProcessor(LocalStorage(tmp_path / "s")).process(session, job)
    session.close()


def test_postprocess_reports_stages_and_finishes(factory, tmp_path, sample_video) -> None:
    import shutil

    import pyarrow as pa
    import pyarrow.parquet as pq

    from volleytrack.core.storage import LocalStorage
    from volleytrack.db.models import Calibration, Team
    from volleytrack.worker.processor import LocalGPUProcessor

    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    video.fps = 25.0
    for name, colour in (("A", "#FF0000"), ("B", "#0000FF")):
        session.add(Team(owner_id=user.id, name=name, color_primary=colour))
    # 20 px = 1 m; the box foot points land inside the court.
    # DE: 20 px = 1 m; die Fußpunkte liegen im Feld.
    h = [[0.05, 0, 0], [0, 0.05, 0], [0, 0, 1]]
    polygon = [[0, 0], [9, 0], [9, 18], [0, 18]]
    session.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={},
            homography=h,
            reprojection_error_px=0.0,
            visible_polygon=polygon,
        )
    )
    job = Job(owner_id=user.id, video_id=video.id, kind="postprocess", status="running")
    session.add(job)
    session.commit()
    base = storage.path_for(video.storage_dir)
    base.mkdir(parents=True)
    shutil.copy(sample_video, base / "proxy.mp4")
    rows = [
        {
            "frame_idx": f,
            "t_s": f / 25.0,
            "track_no": no,
            "x1": 40.0 + 80 * no,
            "y1": 20.0,
            "x2": 70.0 + 80 * no,
            "y2": 100.0,
            "conf": 0.9,
        }
        for f in range(25)
        for no in (1, 2)
    ]
    pq.write_table(pa.Table.from_pylist(rows), base / "tracks_raw.parquet")

    processor = LocalGPUProcessor(storage)
    stages: list[str] = []
    original = processor._stage_progress

    def spy(db, job, stage, start, end):
        stages.append(stage)
        return original(db, job, stage, start, end)

    processor._stage_progress = spy
    processor.process(session, job)
    session.close()

    session = factory()
    stored = session.scalar(select(Job).where(Job.kind == "postprocess"))
    assert stored.status == "done", stored.error
    assert stages == [
        "camera motion",
        "filtering tracks",
        "positions",
        "team colours",
        "player identities",
    ]
    assert (base / "positions.parquet").exists()
    # Kept tracks get a slot label: team letter (or "?") + slot number.
    # DE: Behaltene Tracks bekommen ein Slot-Label: Teambuchstabe (oder "?") + Nummer.
    identities = json.loads((base / "identities.json").read_text())
    assert identities
    assert all(label[0] in "AB?" and label[1:].isdigit() for label in identities.values())
    # The event has no teams: slots split by side of the net; both feet are at y = 5 m.
    # DE: Das Event hat keine Teams: Slots nach Netzseite; beide Füße bei y = 5 m.
    assert {label[0] for label in identities.values()} == {"A"}

    # A second postprocess (e.g. after a track edit) reuses the cached camera motion and
    # jersey colours instead of reading the video again.
    # DE: Ein zweites Postprocessing (z. B. nach einem Edit) nutzt Kamerabewegung und
    # Trikotfarben aus dem Cache, statt das Video erneut zu lesen.
    import volleytrack.worker.processor as processor_module

    def fail(*args, **kwargs):
        raise AssertionError("video must not be read again")

    original_motion = processor_module.detect_camera_motion
    original_colors = processor_module.sample_jersey_colors
    processor_module.detect_camera_motion = fail
    processor_module.sample_jersey_colors = fail
    try:
        session = factory()
        again = Job(owner_id=user.id, video_id=video.id, kind="postprocess", status="running")
        session.add(again)
        session.commit()
        processor.process(session, again)
        session.close()
    finally:
        processor_module.detect_camera_motion = original_motion
        processor_module.sample_jersey_colors = original_colors
    session = factory()
    assert session.get(Job, again.id).status == "done", session.get(Job, again.id).error
    session.close()


def test_ball_job_writes_trajectory_and_stats_hints(
    factory, tmp_path, monkeypatch, long_sample_video
) -> None:
    import shutil

    from volleytrack.core.storage import LocalStorage
    from volleytrack.cv import ball as ball_cv
    from volleytrack.db.models import Calibration, Rally
    from volleytrack.worker.processor import LocalGPUProcessor

    # Ball flies across, falls and bounces at frame 40 (synthetic, no GPU).
    # DE: Ball fliegt, fällt und springt bei Frame 40 auf (synthetisch, ohne GPU).
    def path(frame: int):
        f = frame % 80
        y = (
            100.0 + 0.3 * (f - 10) ** 2
            if f <= 40
            else 370.0 - 18.0 * (f - 40) + 0.3 * (f - 40) ** 2
        )
        return (40.0 + 3.0 * f, y)

    monkeypatch.setattr(
        ball_cv, "make_ball_detector", lambda *_args: ball_cv.FakeBallDetector(path)
    )
    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    video.fps, video.width = 25.0, 640
    proxy = storage.path_for(f"{video.storage_dir}/proxy.mp4")
    proxy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(long_sample_video, proxy)
    ball_job = Job(owner_id=user.id, video_id=video.id, kind="ball", status="running")
    session.add(ball_job)
    session.commit()

    LocalGPUProcessor(storage).process(session, ball_job)
    assert ball_job.status == "done", ball_job.error
    assert ball_job.stage.startswith("ball in ")
    track = ball_cv.read_ball_track(storage.path_for(f"{video.storage_dir}/ball_track.parquet"))
    assert len(track) >= 45

    # Stats then store a hint for a manual rally around the bounce.
    # DE: Die Statistik speichert dann einen Hinweis für einen manuellen Ballwechsel.
    session.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={},
            homography=np.diag([0.04, 0.04, 1.0]).tolist(),
            visible_polygon=[[0, 0], [9, 0], [9, 18], [0, 18]],
            reprojection_error_px=0.0,
        )
    )
    session.add(Rally(video_id=video.id, frame_start=5, frame_end=42, source="manual"))
    stats_job = Job(owner_id=user.id, video_id=video.id, kind="stats", status="running")
    session.add(stats_job)
    session.commit()
    _write_positions(storage.path_for(f"{video.storage_dir}/positions.parquet"))
    LocalGPUProcessor(storage).process(session, stats_job)
    assert stats_job.status == "done", stats_job.error
    hints = json.loads(storage.path_for(f"{video.storage_dir}/ball_hints.json").read_text())
    manual = next(h for h in hints.values() if h and h["end_frame"] == 40)
    assert manual["confidence"] == "high"
    assert manual["landing"] == "in"
    session.close()


def test_stats_fills_point_winner_from_sure_ball_hint(factory, tmp_path, monkeypatch) -> None:
    from volleytrack.core.storage import LocalStorage
    from volleytrack.cv import ball as ball_cv
    from volleytrack.db.models import Rally, Team
    from volleytrack.worker.processor import LocalGPUProcessor

    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    session.scalar(select(Event)).kind = "training"  # only the manual rallies below
    video.fps = 25.0
    team_a = Team(owner_id=user.id, name="A", color_primary="#22C55E")
    team_b = Team(owner_id=user.id, name="B", color_primary="#3B82F6")
    session.add_all([team_a, team_b])
    session.flush()
    session.add_all(
        [
            Rally(video_id=video.id, frame_start=10, frame_end=40, source="manual"),
            Rally(
                video_id=video.id,
                frame_start=60,
                frame_end=90,
                source="manual",
                point_team_id=team_b.id,
                point_source="manual",
            ),
            Rally(video_id=video.id, frame_start=120, frame_end=150, source="manual"),
        ]
    )
    job = Job(owner_id=user.id, video_id=video.id, kind="stats", status="running")
    session.add(job)
    session.commit()
    _write_positions(storage.path_for(f"{video.storage_dir}/positions.parquet"))

    # Sure hint (bounce seen) for the first two rallies, an unsure one for the third.
    # DE: Sicherer Hinweis für die ersten zwei Ballwechsel, unsicherer für den dritten.
    def fake_hint(frame_start, *_args, **_kwargs):
        sure = frame_start < 100
        return {"confidence": "high" if sure else "low", "winner_team_id": team_a.id}

    monkeypatch.setattr(ball_cv, "rally_hint", fake_hint)
    LocalGPUProcessor(storage).process(session, job)
    assert job.status == "done", job.error
    rallies = session.scalars(select(Rally).order_by(Rally.frame_start)).all()
    assert (rallies[0].point_team_id, rallies[0].point_source) == (team_a.id, "auto")
    assert (rallies[1].point_team_id, rallies[1].point_source) == (team_b.id, "manual")
    assert (rallies[2].point_team_id, rallies[2].point_source) == (None, None)
    session.close()


def test_detect_adds_far_half_crop_when_calibrated(factory, tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    from volleytrack.core.storage import LocalStorage
    from volleytrack.cv.detect import CropDetector, DetectionSummary
    from volleytrack.cv.geometry import estimate_homography
    from volleytrack.db.models import Calibration
    from volleytrack.worker import processor as processor_module

    used: dict = {}

    def fake_detect_video(src, out, detector, **kwargs):
        used["detector"], used["model"] = detector, kwargs["model"]
        return DetectionSummary(frames_processed=10, total_frames=10, detections=5, elapsed_s=1.0)

    monkeypatch.setattr(processor_module, "UltralyticsDetector", lambda **_: object())
    monkeypatch.setattr(processor_module, "detect_video", fake_detect_video)
    monkeypatch.setattr(
        processor_module, "ffprobe", lambda _path: SimpleNamespace(width=1920, height=1080)
    )
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    h = estimate_homography(
        [(300, 1000), (1620, 1000), (1320, 520), (600, 520)], [(0, 0), (9, 0), (9, 18), (0, 18)]
    )
    session.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={},
            homography=h.tolist(),
            reprojection_error_px=0.0,
            visible_polygon=[],
        )
    )
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    detect = session.scalar(select(Job).where(Job.kind == "detect"))
    detect.status = "running"
    session.commit()

    processor_module.LocalGPUProcessor(LocalStorage(tmp_path / "storage")).process(session, detect)

    assert isinstance(used["detector"], CropDetector)
    assert "+far" in used["model"]
    session.refresh(detect)
    assert "far half" in detect.stage
    session.close()


def test_postprocess_uses_clicked_players_and_bridges_gaps(
    factory, tmp_path, sample_video, monkeypatch
) -> None:
    # A player clicked with number 7 on frame 0 is lost for 1 s and found again by a new
    # raw track: both tracks become one slot numbered 7, and the gap gets estimated
    # positions (flagged) and moved boxes for the overlay.
    # DE: Ein mit Nummer 7 angeklickter Spieler geht 1 s verloren und wird von einem
    # neuen Roh-Track wiedergefunden: ein Slot mit Nummer 7, Lücke geschätzt (markiert).
    import shutil
    import sqlite3

    import pyarrow as pa
    import pyarrow.parquet as pq

    from volleytrack.core.storage import LocalStorage
    from volleytrack.db.models import Calibration, Event, Player, PlayerAnchor, Team, Track
    from volleytrack.worker import processor as processor_module
    from volleytrack.worker.processor import LocalGPUProcessor

    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    video.fps = 25.0
    teams = []
    for name, colour in (("A", "#FF0000"), ("B", "#0000FF")):
        team = Team(owner_id=user.id, name=name, color_primary=colour)
        session.add(team)
        teams.append(team)
    session.flush()
    event = session.get(Event, video.event_id)
    event.team_a_id, event.team_b_id = teams[0].id, teams[1].id
    session.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={},
            homography=[[0.05, 0, 0], [0, 0.05, 0], [0, 0, 1]],
            reprojection_error_px=0.0,
            visible_polygon=[[0, 0], [9, 0], [9, 18], [0, 18]],
            near_side_team_id=teams[0].id,
        )
    )
    # Feet of track 1 at (55, 100) px = (2.75, 5) m.
    # DE: Füße von Track 1 bei (55, 100) px = (2,75, 5) m.
    session.add(
        PlayerAnchor(
            owner_id=user.id,
            video_id=video.id,
            frame_idx=0,
            x_px=55.0,
            y_px=99.0,
            side="near",
            team_id=teams[0].id,
            number=7,
        )
    )
    job = Job(owner_id=user.id, video_id=video.id, kind="postprocess", status="running")
    session.add(job)
    session.commit()
    base = storage.path_for(video.storage_dir)
    base.mkdir(parents=True)
    shutil.copy(sample_video, base / "proxy.mp4")

    def row(f: int, no: int, x: float) -> dict:
        return {
            "frame_idx": f,
            "t_s": f / 25.0,
            "track_no": no,
            "x1": x,
            "y1": 20.0,
            "x2": x + 30.0,
            "y2": 100.0,
            "conf": 0.9,
        }

    rows = [row(f, 1, 40.0) for f in range(25)]
    rows += [row(f, 3, 40.0 + 0.8 * (f - 24)) for f in range(50, 75)]  # same player, back
    rows += [row(f, 2, 120.0) for f in range(75)]  # a teammate seen all along
    rows.sort(key=lambda r: (r["frame_idx"], r["track_no"]))
    pq.write_table(pa.Table.from_pylist(rows), base / "tracks_raw.parquet")

    # While a slow step computes, the API must still be able to write.
    # DE: Während ein langsamer Schritt rechnet, muss die API weiter schreiben können.
    writable: list[str] = []
    for name in ("fill_identity_gaps", "estimated_boxes", "sample_jersey_colors"):

        def checked(*args, _name=name, _real=getattr(processor_module, name), **kwargs):
            other = sqlite3.connect(tmp_path / "w.db", timeout=0)
            other.execute("BEGIN IMMEDIATE")
            other.close()
            writable.append(_name)
            return _real(*args, **kwargs)

        monkeypatch.setattr(processor_module, name, checked)

    LocalGPUProcessor(storage).process(session, job)
    session.close()
    assert len(writable) == 3

    session = factory()
    assert session.get(Job, job.id).status == "done", session.get(Job, job.id).error
    identities = json.loads((base / "identities.json").read_text())
    assert identities["1"] == identities["3"] != identities["2"]
    tracks = {t.track_no: t for t in session.scalars(select(Track))}
    seven = session.scalar(select(Player).where(Player.number == 7))
    assert tracks[1].player_id == tracks[3].player_id == seven.id
    assert tracks[2].player_id is None

    positions = pq.read_table(base / "positions.parquet").to_pylist()
    estimated = sorted(p["frame_idx"] for p in positions if p["estimated"])
    assert estimated == list(range(25, 50))
    boxes = pq.read_table(base / "estimated_boxes.parquet").to_pylist()
    assert {b["track_no"] for b in boxes} == {1}
    assert len(boxes) == 25
    session.close()


def test_edit_after_cancelled_reprocess_still_runs(factory) -> None:
    # Regression: the refresh waited forever for the cancelled "track" job.
    # DE: Regression: die Aktualisierung wartete ewig auf den abgebrochenen Track-Job.
    from volleytrack.services.track_edits import _enqueue_refresh

    session = factory()
    user, video = session.scalar(select(User)), session.scalar(select(Video))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    detect = jobs_service.claim_next_job(session)
    jobs_service.cancel_job(session, user, detect.id)
    _enqueue_refresh(session, user, video_id=video.id)
    session.commit()
    assert jobs_service.claim_next_job(session).kind == "postprocess"
    session.close()


def test_second_run_is_refused_and_failure_spares_other_work(factory) -> None:
    from volleytrack.services.track_edits import _enqueue_refresh

    session = factory()
    user, video = session.scalar(select(User)), session.scalar(select(Video))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    for enqueue in (jobs_service.enqueue_process, jobs_service.enqueue_ball):
        with pytest.raises(jobs_service.AlreadyProcessing):
            enqueue(session, user, video.id, "balanced")
    detect = jobs_service.claim_next_job(session)
    session.query(Job).filter(Job.kind == "postprocess").update({"status": "running"})
    _enqueue_refresh(session, user, video_id=video.id)
    session.commit()
    detect.status = "failed"
    assert jobs_service.cancel_downstream(session, detect) == 4
    session.commit()
    assert jobs_service.claim_next_job(session).kind == "postprocess"  # the separate refresh
    session.close()


def test_retry_of_a_later_step_restarts_the_failed_one(factory) -> None:
    session = factory()
    user, video = session.scalar(select(User)), session.scalar(select(Video))
    jobs_service.enqueue_process(session, user, video.id, "balanced")
    detect = jobs_service.claim_next_job(session)
    detect.status = "failed"
    jobs_service.cancel_downstream(session, detect)
    session.commit()
    track = session.scalar(select(Job).where(Job.kind == "track"))
    jobs_service.retry_job(session, user, track.id)
    assert jobs_service.claim_next_job(session).kind == "detect"
    session.close()


def test_failed_reprocess_keeps_a_processed_video_usable(factory, tmp_path) -> None:
    from volleytrack.core.storage import LocalStorage
    from volleytrack.worker.processor import LocalGPUProcessor

    storage = LocalStorage(tmp_path / "storage")
    storage.save("x/stats.json", b"{}")
    job_id = _add_job(factory, "track", status="running")
    session = factory()
    LocalGPUProcessor(storage).process(session, session.get(Job, job_id))
    assert session.get(Job, job_id).status == "failed"
    assert session.scalar(select(Video)).status == "processed"
    session.close()


def test_postprocess_after_edits_reads_no_video_for_a_merge(
    factory, tmp_path, monkeypatch, sample_video
) -> None:
    # Two pieces of one player and a mixed track: merge, split and delete all reach the
    # positions; jersey colours are only read for the pieces the split made.
    # DE: Zwei Stücke eines Spielers und ein gemischter Track: Merge, Split und Löschen
    # wirken auf die Positionen; Farben werden nur für die Split-Stücke gelesen.
    import shutil

    import pyarrow as pa
    import pyarrow.parquet as pq

    import volleytrack.worker.processor as processor_module
    from volleytrack.core.storage import LocalStorage
    from volleytrack.db.models import Calibration, Team
    from volleytrack.services import track_edits as edits_service
    from volleytrack.worker.processor import LocalGPUProcessor

    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    video.fps = 25.0
    teams = [
        Team(owner_id=user.id, name=name, color_primary=colour)
        for name, colour in (("A", "#FF0000"), ("B", "#0000FF"))
    ]
    session.add_all(teams)
    session.flush()
    event = session.get(Event, video.event_id)
    event.team_a_id, event.team_b_id = teams[0].id, teams[1].id
    session.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={},
            homography=[[0.05, 0, 0], [0, 0.05, 0], [0, 0, 1]],
            reprojection_error_px=0.0,
            visible_polygon=[[0, 0], [9, 0], [9, 18], [0, 18]],
        )
    )
    session.commit()
    base = storage.path_for(video.storage_dir)
    base.mkdir(parents=True)
    shutil.copy(sample_video, base / "proxy.mp4")
    spans = {1: (0, 29, 20.0), 2: (32, 70, 20.0), 3: (0, 70, 70.0), 4: (0, 70, 120.0)}
    rows = [
        {"frame_idx": f, "t_s": f / 25.0, "track_no": no}
        | {"x1": x, "y1": 20.0, "x2": x + 30.0, "y2": 100.0, "conf": 0.9}
        for no, (first, last, x) in spans.items()
        for f in range(first, last + 1)
    ]
    pq.write_table(pa.Table.from_pylist(rows), base / "tracks_raw.parquet")

    sampled: list[set[str]] = []

    def fake_colors(_path, sample_rows, **_kwargs):
        names = {r["track_id"] for r in sample_rows}
        sampled.append(names)
        return {name: (50.0, 60.0, 40.0) for name in names}

    monkeypatch.setattr(processor_module, "sample_jersey_colors", fake_colors)

    def postprocess() -> dict[str, tuple[int, int]]:
        job = Job(owner_id=user.id, video_id=video.id, kind="postprocess", status="running")
        session.add(job)
        session.commit()
        LocalGPUProcessor(storage).process(session, job)
        assert job.status == "done", job.error
        frames: dict[str, list[int]] = {}
        for p in pq.read_table(base / "positions.parquet").to_pylist():
            if not p["estimated"]:
                frames.setdefault(p["track_id"], []).append(p["frame_idx"])
        return {no: (min(f), max(f)) for no, f in frames.items()}

    assert postprocess() == {"1": (0, 29), "2": (32, 70), "3": (0, 70), "4": (0, 70)}
    assert sampled == [{"1:0-29", "2:32-70", "3:0-70", "4:0-70"}]

    ids = {"video_id": video.id}
    edits_service.merge_tracks(session, user, storage, **ids, track_nos=[1, 2])
    edits_service.hide_or_restore(session, user, storage, **ids, track_no=4, hide=True)
    assert postprocess() == {"1": (0, 70), "3": (0, 70)}
    assert len(sampled) == 1

    edits_service.split_track(session, user, storage, **ids, track_no=3, frame_idx=35)
    assert postprocess() == {"1": (0, 70), "3": (0, 34), "100001": (35, 70)}
    assert sampled[1:] == [{"3:0-34", "3:35-70"}]

    for _ in range(3):
        edits_service.undo_last(session, user, storage, video.id)
    assert set(postprocess()) == {"1", "2", "3", "4"}
    session.close()


def test_new_tracking_run_keeps_numbers_on_the_same_people(factory, tmp_path, monkeypatch) -> None:
    # Regression: after "process again" the numbers sat on whoever got the old track number.
    # DE: Regression: nach erneutem Verarbeiten saßen die Nummern auf fremden Personen.
    import pyarrow as pa
    import pyarrow.parquet as pq

    import volleytrack.worker.processor as processor_module
    from volleytrack.core.storage import LocalStorage
    from volleytrack.db.models import Player, Team, Track, TrackEdit
    from volleytrack.services import track_edits as edits_service
    from volleytrack.services import tracks as tracks_service
    from volleytrack.worker.processor import LocalGPUProcessor

    def write(path, left: int, right: int) -> None:
        rows = [
            {"frame_idx": f, "t_s": f / 25.0, "track_no": no}
            | {"x1": x, "y1": 20.0, "x2": x + 40.0, "y2": 120.0, "conf": 0.9}
            for f in range(50)
            for no, x in ((left, 0.0), (right, 300.0))
        ]
        pq.write_table(pa.Table.from_pylist(rows), path)

    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    team = Team(owner_id=user.id, name="A", color_primary="#FF0000")
    session.add(team)
    base = storage.path_for(video.storage_dir)
    base.mkdir(parents=True)
    write(base / "tracks_raw.parquet", left=1, right=2)
    tracks_service.populate_tracks(session, video, storage)
    edits_service.assign_tracks(
        session, user, storage, video_id=video.id, track_nos=[1], team_id=team.id, number=7
    )
    edits_service.hide_or_restore(session, user, storage, video_id=video.id, track_no=2, hide=True)

    monkeypatch.setattr(
        processor_module, "track_video", lambda _src, dst, **_kw: write(dst, left=2, right=1)
    )
    job = Job(owner_id=user.id, video_id=video.id, kind="track", status="running")
    session.add(job)
    session.commit()
    LocalGPUProcessor(storage).process(session, job)

    assert job.status == "done", job.error
    assert job.stage == "2 tracks, 2/2 edits kept"
    seven = session.scalar(select(Player).where(Player.number == 7))
    tracks = {t.track_no: t for t in session.scalars(select(Track))}
    assert tracks[2].player_id == seven.id and not tracks[2].hidden
    assert tracks[1].player_id is None and tracks[1].hidden
    # The log only grows: old edits undone, translated ones appended.
    # DE: Das Log wächst nur: alte Edits rückgängig, übersetzte angehängt.
    assert sorted(e.undone for e in session.scalars(select(TrackEdit))) == [
        False,
        False,
        True,
        True,
    ]
    session.close()


def test_teams_follow_a_side_switch(factory, tmp_path, sample_video) -> None:
    """The same half is the other team after the marked frame; a track across it keeps its team.

    DE: Dieselbe Hälfte gehört nach dem markierten Frame dem anderen Team; ein Track über
    den Wechsel hinweg behält sein Team.
    """
    import shutil

    import pyarrow as pa
    import pyarrow.parquet as pq

    from volleytrack.core.storage import LocalStorage
    from volleytrack.db.models import Calibration, Event, Team, Track
    from volleytrack.worker.processor import LocalGPUProcessor

    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    ours = Team(owner_id=user.id, name="A", color_primary="#101010")
    theirs = Team(owner_id=user.id, name="B", color_primary="#121212")
    session.add_all([ours, theirs])
    session.flush()
    event = session.get(Event, video.event_id)
    event.team_a_id, event.team_b_id = ours.id, theirs.id
    video.fps, video.side_switches = 25.0, [50]
    session.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={},
            homography=[[0.05, 0, 0], [0, 0.1, 0], [0, 0, 1]],
            reprojection_error_px=0.0,
            visible_polygon=[[0, 0], [9, 0], [9, 18], [0, 18]],
            near_side_team_id=ours.id,
        )
    )
    job = Job(owner_id=user.id, video_id=video.id, kind="postprocess", status="running")
    session.add(job)
    session.commit()
    base = storage.path_for(video.storage_dir)
    base.mkdir(parents=True)
    shutil.copy(sample_video, base / "proxy.mp4")

    def row(f: int, no: int, x: float, feet: float) -> dict:
        box = {"x1": x, "y1": feet - 20.0, "x2": x + 20.0, "y2": feet}
        return {"frame_idx": f, "t_s": f / 25.0, "track_no": no, **box, "conf": 0.9}

    rows = [row(f, 1, 20.0, 40.0) for f in range(45)]  # near half before the switch
    rows += [row(f, 2, 60.0, 40.0) for f in range(55, 130)]  # near half after it
    rows += [row(f, 3, 120.0, 140.0 if f < 50 else 40.0) for f in range(130)]  # far, then near
    rows.sort(key=lambda r: (r["frame_idx"], r["track_no"]))
    pq.write_table(pa.Table.from_pylist(rows), base / "tracks_raw.parquet")

    LocalGPUProcessor(storage).process(session, job)
    assert session.get(Job, job.id).status == "done", session.get(Job, job.id).error
    session.expire_all()
    found = {t.track_no: t.team_id for t in session.scalars(select(Track))}
    assert found == {1: ours.id, 2: theirs.id, 3: theirs.id}


def test_slots_find_each_other_across_a_side_switch(factory, tmp_path) -> None:
    from volleytrack.core.storage import LocalStorage
    from volleytrack.cv.rows import Rows
    from volleytrack.db.models import Track
    from volleytrack.services.identities import compute_identities

    session = factory()
    video = session.scalar(select(Video))
    # Two players of one side, left and right; after frame 100 both stand on the other half,
    # turned by 180° (x and y mirrored). Event without teams: groups by side.
    feet = {1: (2.0, 4.0), 2: (7.0, 4.0), 3: (7.0, 14.0), 4: (2.0, 14.0)}
    rows = [
        {"frame_idx": f, "t_s": f / 25.0, "track_no": no}
        | {"x1": x, "x2": x, "y1": y - 1, "y2": y, "conf": 0.9}
        for no, (x, y) in feet.items()
        for f in (range(0, 80) if no < 3 else range(180, 260))
    ]
    session.add_all(
        Track(video_id=video.id, track_no=no, frame_from=0, frame_to=260) for no in feet
    )
    session.commit()
    storage = LocalStorage(tmp_path / "storage")
    storage.path_for(video.storage_dir).mkdir(parents=True)
    slots, _ = compute_identities(
        session,
        video,
        storage,
        Rows.of(rows),
        np.eye(3),
        side_switches=[100],
    )
    assert slots[1] == slots[3] != slots[2] == slots[4]
    assert {slot[0] for slot in slots.values()} == {"A"}


def test_looks_join_players_and_name_them_by_the_read_number(factory, tmp_path) -> None:
    """Two players swap places while hidden: slots follow the looks, numbers the jerseys.

    A number given by the owner stays above the read ones.
    DE: Zwei Spieler tauschen verdeckt die Plätze: Slots folgen dem Aussehen, Nummern dem
    Trikot. Eine Nummer des Besitzers steht über den gelesenen.
    """
    import pyarrow as pa
    import pyarrow.parquet as pq

    from volleytrack.core.storage import LocalStorage
    from volleytrack.cv.appearance import LOOK_DIMS, Looks
    from volleytrack.db.models import Calibration, Event, Player, Team, Track
    from volleytrack.services import looks as looks_service
    from volleytrack.services import track_edits as edits_service
    from volleytrack.services.identities import load_identities
    from volleytrack.worker.processor import LocalGPUProcessor

    storage = LocalStorage(tmp_path / "storage")
    session = factory()
    video = session.scalar(select(Video))
    user = session.scalar(select(User))
    ours = Team(owner_id=user.id, name="A", color_primary="#101010")
    theirs = Team(owner_id=user.id, name="B", color_primary="#121212")
    session.add_all([ours, theirs])
    session.flush()
    event = session.get(Event, video.event_id)
    event.team_a_id, event.team_b_id = ours.id, theirs.id
    video.fps, video.media_deleted = 25.0, True
    session.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={},
            homography=[[0.05, 0, 0], [0, 0.1, 0], [0, 0, 1]],
            reprojection_error_px=0.0,
            visible_polygon=[[0, 0], [9, 0], [9, 18], [0, 18]],
            near_side_team_id=ours.id,
        )
    )
    base = storage.path_for(video.storage_dir)
    base.mkdir(parents=True)

    def row(f: int, no: int, x: float) -> dict:
        box = {"x1": x, "y1": 20.0, "x2": x + 20.0, "y2": 40.0}
        return {"frame_idx": f, "t_s": f / 25.0, "track_no": no, **box, "conf": 0.9}

    tracks = {1: (0, 40.0), 2: (0, 120.0), 3: (90, 40.0), 4: (90, 120.0)}
    rows = [row(f, no, x) for no, (start, x) in tracks.items() for f in range(start, start + 75)]
    rows.sort(key=lambda r: (r["frame_idx"], r["track_no"]))
    pq.write_table(pa.Table.from_pylist(rows), base / "tracks_raw.parquet")
    who = {1: 0, 2: 1, 3: 1, 4: 0}
    seen = [r for r in rows if r["frame_idx"] % 6 == 0]
    look = np.zeros((len(seen), LOOK_DIMS), dtype=np.float32)
    look[np.arange(len(seen)), [who[r["track_no"]] for r in seen]] = 1.0
    looks_service.save_looks(
        storage,
        video,
        Looks(
            frame_idx=np.array([r["frame_idx"] for r in seen]),
            track_no=np.array([r["track_no"] for r in seen]),
            look=look,
            weight=np.ones(len(seen)),
            number=np.array([(7, 17)[who[r["track_no"]]] for r in seen]),
            chance=np.full(len(seen), 0.95),
        ),
    )

    def process() -> dict[int, int | None]:
        job = Job(owner_id=user.id, video_id=video.id, kind="postprocess", status="running")
        session.add(job)
        session.commit()
        LocalGPUProcessor(storage).process(session, job)
        assert session.get(Job, job.id).status == "done", session.get(Job, job.id).error
        session.expire_all()
        number = {p.id: p.number for p in session.scalars(select(Player))}
        return {t.track_no: number.get(t.player_id) for t in session.scalars(select(Track))}

    assert process() == {1: 7, 2: 17, 3: 17, 4: 7}
    slots = load_identities(session, storage, video)
    assert slots[1] == slots[4] != slots[2] == slots[3]

    edits_service.assign_tracks(
        session, user, storage, video_id=video.id, track_nos=[1, 4], team_id=ours.id, number=8
    )
    assert process() == {1: 8, 2: 17, 3: 17, 4: 8}
    # 17 now belongs to the first slot, so it is not read into the second one.
    # DE: Die 17 gehört jetzt dem ersten Slot und wird nicht mehr in den zweiten gelesen.
    edits_service.assign_tracks(
        session, user, storage, video_id=video.id, track_nos=[1, 4], team_id=ours.id, number=17
    )
    assert process() == {1: 17, 2: None, 3: None, 4: 17}

    # Without looks (older videos) place decides, as before.
    # DE: Ohne Aussehen (ältere Videos) entscheidet wie bisher der Ort.
    looks_service.save_looks(storage, video, None)
    process()
    slots = load_identities(session, storage, video)
    assert slots[1] == slots[3] != slots[2] == slots[4]
    session.close()
