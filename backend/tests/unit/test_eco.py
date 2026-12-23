"""Tests for the "eco" preset (D41): schedule, play search, engines, cooling, the pass, jobs.

DE: Tests für das Preset "eco": Zeitplan, Spielsuche, Engines, Kühlung, Lauf, Jobs.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pyarrow.parquet as pq
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from volleytrack.cv import eco, engines
from volleytrack.cv.cooling import GpuCooler
from volleytrack.cv.detect import (
    Detections,
    DetectionStream,
    FakeDetector,
    detect_streams,
    fake_keypoints,
)
from volleytrack.cv.play import (
    above_horizon,
    camera_height_m,
    can_search_play,
    find_play,
    merge_spans,
)
from volleytrack.cv.rows import Rows
from volleytrack.cv.schedule import FrameSchedule, idle_stride_for
from volleytrack.cv.track import track_video
from volleytrack.db.models import Base, Calibration, Event, Job, Rally, User, Video

NO_BOX = Detections(boxes=np.empty((0, 5), dtype=np.float32))


def camera(height_m: float, width: int, height: int, tilt_deg: float = 8.0) -> np.ndarray:
    """Homography image → court of a camera 5 m behind the near end line.

    DE: Homographie Bild → Feld einer Kamera 5 m hinter der nahen Grundlinie.
    """
    focal = 0.8 * width
    tilt = np.radians(tilt_deg)
    # Camera axes in court coordinates (x right, y away from the camera, z up).
    # DE: Kameraachsen in Feldkoordinaten.
    right = np.array([1.0, 0.0, 0.0])
    forward = np.array([0.0, np.cos(tilt), -np.sin(tilt)])
    down = np.cross(forward, right)
    rotation = np.stack([right, down, forward])
    translation = -rotation @ np.array([4.5, -5.0, height_m])
    intrinsics = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1.0]])
    to_image = intrinsics @ np.column_stack([rotation[:, 0], rotation[:, 1], translation])
    return np.linalg.inv(to_image)


# --- schedule -------------------------------------------------------------------------


def test_schedule_is_dense_in_play_and_thin_in_breaks() -> None:
    schedule = FrameSchedule(stride=2, play=((10, 15), (30, 40)), idle_stride=6)
    wanted = [i for i in range(50) if schedule.wants(i)]
    assert wanted == [0, 6, 10, 12, 14, 18, 24, 30, 32, 34, 36, 38, 40, 42, 48]
    assert schedule.count(50) == len(wanted)
    no_breaks = FrameSchedule(stride=1, play=((10, 15),))
    assert [i for i in range(50) if no_breaks.wants(i)] == list(range(10, 16))
    assert no_breaks.count(50) == 6
    assert FrameSchedule(2).count(25) == 13


def test_idle_stride_stays_on_the_tracker_grid() -> None:
    assert idle_stride_for(30.0, 2, 5.0) == 6
    assert idle_stride_for(25.0, 2, 5.0) % 2 == 0
    assert idle_stride_for(5.0, 2, 5.0) == 2
    with pytest.raises(ValueError):
        FrameSchedule(stride=2, idle_stride=5)


# --- play search ----------------------------------------------------------------------


@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_horizon_is_at_camera_height(sign) -> None:
    # A homography is defined up to its sign (DE: nur bis auf das Vorzeichen bestimmt).
    h = sign * camera(2.6, 1920, 1080)
    assert camera_height_m(h) == pytest.approx(2.6, abs=0.1)
    horizon_y = 540 - 0.8 * 1920 * np.tan(np.radians(8.0))
    mask = above_horizon(h, np.array([[900, horizon_y - 20], [900, horizon_y + 20]]))
    assert mask.tolist() == [True, False]
    assert can_search_play(h, 1920, 1080)


def test_no_play_search_from_a_high_or_steep_camera() -> None:
    assert not can_search_play(camera(7.0, 1920, 1080), 1920, 1080)
    assert not can_search_play(camera(2.6, 1920, 1080, tilt_deg=30.0), 1920, 1080)


def _ball_rows(points: list[tuple[int, float, float]]) -> Rows:
    return Rows.of(
        [
            {
                "frame_idx": f,
                "t_s": f / 30,
                "x1": x - 10,
                "y1": y - 10,
                "x2": x + 10,
                "y2": y + 10,
                "conf": 0.3,
            }
            for f, x, y in points
        ]
    )


def _search(points: list[tuple[int, float, float]], total: int = 3000):
    return find_play(
        _ball_rows(points),
        homography=camera(2.6, 1920, 1080),
        width_px=1920,
        height_px=1080,
        fps=30.0,
        sample_stride=6,
        total_frames=total,
    )


def test_play_is_where_the_ball_flies() -> None:
    flying = [(f, 500.0 + f % 600, 150.0) for f in range(600, 900, 30)]
    later = [(f, 700.0 + f % 500, 200.0) for f in range(2100, 2400, 60)]
    rolling = [(f, 300.0 + f % 900, 800.0) for f in range(1200, 1800, 6)]
    # A lamp the model takes for a ball. DE: Eine Lampe, die das Modell für einen Ball hält.
    lamp = [(f, 960.0, 60.0) for f in range(0, 3000, 6)]
    play = _search(flying + later + rolling + lamp)
    # 4 s before the first and 3 s after the last sighting of each rally.
    # DE: 4 s vor der ersten und 3 s nach der letzten Sichtung.
    assert play == ((480, 870 + 90), (1980, 2340 + 90))


def test_play_search_that_finds_next_to_nothing_is_a_failure() -> None:
    assert _search([(600, 700.0, 150.0)], total=30000) is None


def test_merge_spans_cuts_and_joins() -> None:
    assert merge_spans([(50, 70), (-5, 10), (12, 20), (95, 200)], total_frames=100, gap=1) == (
        (0, 20),
        (50, 70),
        (95, 99),
    )


# --- one pass, several detectors ------------------------------------------------------


def test_streams_keep_their_own_frames_and_resume_apart(tmp_path, make_video) -> None:
    src = make_video(tmp_path / "v.mp4", frames=50)
    seen: list[tuple[str, int]] = []

    class Counting(FakeDetector):
        def __init__(self, name: str, fail_after: int | None = None) -> None:
            super().__init__()
            self.name, self.left = name, fail_after

        def detect(self, frames):
            if self.left is not None:
                if self.left == 0:
                    raise RuntimeError("power cut")
                self.left -= 1
            seen.append((self.name, len(frames)))
            return super().detect(frames)

    def streams(fail_after: int | None = None) -> list[DetectionStream]:
        return [
            DetectionStream(tmp_path / "a", Counting("a"), FrameSchedule(2), 4, "p", "m"),
            DetectionStream(
                tmp_path / "b",
                Counting("b", fail_after),
                FrameSchedule(1, ((20, 39),)),
                4,
                "p",
                "m",
            ),
        ]

    with pytest.raises(RuntimeError, match="power cut"):
        detect_streams(src, streams(fail_after=3), checkpoint_interval=4)
    first, second = detect_streams(src, streams(), checkpoint_interval=4)
    assert first.frames_resumed > 0 and second.frames_resumed == 12
    assert (first.frames_done, second.frames_done) == (25, 20)

    def frames(folder: str) -> list[int]:
        parts = sorted((tmp_path / folder).glob("part-*.parquet"))
        return [f for part in parts for f in pq.read_table(part)["frame_idx"].to_pylist()]

    assert frames("a") == list(range(0, 50, 2))
    assert frames("b") == list(range(20, 40))


# --- tracking through thinned-out breaks ----------------------------------------------


def test_players_keep_their_track_through_a_break(tmp_path) -> None:
    """People move at up to 2.4 m/s; frames 200–500 are a break, sampled five times a second."""
    schedule = FrameSchedule(2, ((0, 199), (501, 700)), 6)
    rng = np.random.default_rng(1)

    class Walkers:
        def __init__(self) -> None:
            self.frames = [i for i in range(700) if schedule.wants(i)]

        def rows(self) -> list[dict]:
            out = []
            for f in self.frames:
                for k in range(4):
                    x = 200.0 + 380 * k + 150.0 * np.sin(f / 30 * 1.6 + k) + rng.normal(0, 1)
                    box = [x, 300.0 + 40 * k, x + 60, 480.0 + 40 * k]
                    out.append(
                        {
                            "frame_idx": f,
                            "t_s": f / 30,
                            **dict(zip(("x1", "y1", "x2", "y2"), box, strict=True)),
                            "conf": 0.45,
                            "kp": fake_keypoints(np.array(box)).reshape(-1).tolist(),
                        }
                    )
            return out

    import pyarrow as pa

    folder = tmp_path / "detections"
    folder.mkdir()
    pq.write_table(pa.Table.from_pylist(Walkers().rows()), folder / "part-00000.parquet")

    def tracks(max_sparse_frames: int) -> Rows:
        path = tmp_path / f"t{max_sparse_frames}.parquet"
        track_video(folder, path, frame_rate=15, stride=2, max_sparse_frames=max_sparse_frames)
        return Rows.read(path)

    rows = tracks(6)
    assert len(set(rows.column("track_no").tolist())) == 4
    at = rows.column("frame_idx")
    in_break = at[(at >= 200) & (at <= 500)]
    # Only looked-at frames are written, never the steps in between.
    # DE: Nur angesehene Frames werden geschrieben, nie die Zwischenschritte.
    assert set(in_break.tolist()) == {f for f in range(200, 501) if schedule.wants(f)}
    assert len(tracks(0)) < len(rows)


# --- cooling --------------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _cooler(clock: _Clock, temperatures: list[float | None], **kwargs) -> GpuCooler:
    values = iter(temperatures)
    last = temperatures[-1]
    return GpuCooler(
        80,
        70,
        read_temperature=lambda: next(values, last),
        clock=clock,
        sleep=clock.sleep,
        **kwargs,
    )


def test_cooler_waits_until_the_card_is_cool() -> None:
    clock = _Clock()
    waits: list[float] = []
    cooler = _cooler(clock, [75, 82, 78, 71, 69], on_wait=waits.append)
    cooler()
    assert cooler.pauses == 0
    clock.now += 11
    cooler()
    assert (cooler.pauses, cooler.paused_s, waits) == (1, 15.0, [82, 78, 71])


def test_cooler_gives_up_on_a_card_that_stays_hot_or_silent() -> None:
    clock = _Clock()
    hot = _cooler(clock, [90], max_pause_s=60)
    hot()
    assert hot.paused_s == 60
    silent = _cooler(clock, [None])
    silent()
    assert silent.paused_s == 0


# --- TensorRT engines -----------------------------------------------------------------


def test_input_shape_matches_letterboxing() -> None:
    assert engines.input_shape(1920, 1080, 1280) == [736, 1280]
    assert engines.input_shape(1920, 1080, 1920) == [1088, 1920]
    assert engines.input_shape(900, 400, 1440, 128) == [640, 1536]


class _Recorder:
    """Detector that only accepts the batch size of its engine.

    DE: Detektor, der nur die Batchgröße seiner Engine annimmt.
    """

    def __init__(self, batch: int | None, broken: bool = False) -> None:
        self.batch, self.broken = batch, broken

    def detect(self, frames):
        if self.broken:
            raise RuntimeError("engine built with another version")
        assert self.batch is None or len(frames) == self.batch
        return [Detections(boxes=np.full((1, 5), f.mean(), dtype=np.float32)) for f in frames]


@pytest.mark.parametrize("broken", [False, True])
def test_engine_gets_full_batches_and_falls_back(tmp_path, broken) -> None:
    engine = tmp_path / "m.engine"
    engine.touch()

    def make(name: str, _size):
        is_engine = name.endswith(".engine")
        return _Recorder(4 if is_engine else None, broken and is_engine)

    detector, used = engines.accelerated(
        make,
        "m.pt",
        picture_size=(64, 32),
        imgsz=64,
        batch=4,
        engines_dir=tmp_path,
        build=lambda *_args, **_kwargs: engine,
    )
    assert used is not broken
    assert engine.exists() is not broken  # a bad engine is built anew next time
    frames = [np.full((32, 64, 3), k, dtype=np.uint8) for k in range(6)]
    assert [d.boxes[0, 0] for d in detector.detect(frames)] == list(range(6))


def test_engine_that_finds_nothing_is_rejected() -> None:
    people = np.tile(np.array([0, 0, 9, 9, 0.9], dtype=np.float32), (4, 1))
    original = SimpleNamespace(detect=lambda frames: [Detections(boxes=people)] * len(frames))
    blind = SimpleNamespace(detect=lambda frames: [NO_BOX] * len(frames))
    photo = np.zeros((8, 8, 3), dtype=np.uint8)
    engines.check_engine(original, original, photo)
    with pytest.raises(RuntimeError, match="0 objects instead of 4"):
        engines.check_engine(original, blind, photo)


# --- the whole pass and its jobs ------------------------------------------------------


@pytest.fixture
def match(tmp_path, make_video):
    """A calibrated 16 s match video in a temporary database and storage."""
    from volleytrack.core.storage import LocalStorage

    engine = create_engine(
        f"sqlite:///{tmp_path / 'e.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    user = User(username="local", role="admin")
    session.add(user)
    session.flush()
    event = Event(owner_id=user.id, kind="match", title="e")
    session.add(event)
    session.flush()
    storage = LocalStorage(tmp_path / "storage")
    proxy = storage.path_for("v/proxy.mp4")
    proxy.parent.mkdir(parents=True)
    make_video(proxy, frames=400)
    video = Video(
        owner_id=user.id, event_id=event.id, original_filename="x.mp4", storage_dir="v", fps=25.0
    )
    session.add(video)
    session.flush()
    from volleytrack.cv.ingest import ffprobe

    meta = ffprobe(proxy)
    video.width, video.height = meta.width, meta.height
    session.add(
        Calibration(
            video_id=video.id,
            frame_idx=0,
            points={},
            homography=camera(2.6, meta.width, meta.height).tolist(),
            reprojection_error_px=0.0,
            visible_polygon=[],
        )
    )
    session.commit()
    yield SimpleNamespace(
        db=session, storage=storage, video=video, event=event, folder=proxy.parent
    )
    session.close()


@pytest.fixture
def fake_models(monkeypatch):
    """Ball seen in the air once, at sample 20 (frame 100 of 25 fps); counts the frames."""
    calls: dict[str, int] = {"play": 0, "person": 0, "ball": 0}

    def make(kind, model, _imgsz, _class_id):
        name = "play" if model == eco.play_cv.PLAY_MODEL else kind

        class Fake:
            sample = 0

            def detect(self, frames):
                calls[name] += len(frames)
                if name == "person":
                    return FakeDetector().detect(frames)
                out = []
                for frame in frames:
                    y = 0.05 * frame.shape[0] if self.sample == 20 else 0.8 * frame.shape[0]
                    x = 0.3 * frame.shape[1] + 7 * (self.sample % 5)
                    box = [[x, y, x + 6, y + 6, 0.5]]
                    out.append(Detections(boxes=np.array(box, dtype=np.float32)))
                    self.sample += 1
                return out

        return Fake()

    monkeypatch.setattr(eco.run_eco, "__kwdefaults__", {**eco.run_eco.__kwdefaults__, "make": make})
    return calls


def _run(match, kind: str) -> Job:
    from volleytrack.worker.processor import LocalGPUProcessor

    job = Job(
        owner_id=match.video.owner_id,
        video_id=match.video.id,
        kind=kind,
        preset="eco",
        status="running",
    )
    match.db.add(job)
    match.db.commit()
    LocalGPUProcessor(match.storage).process(match.db, job)
    assert job.status == "done", job.error
    return job


def test_eco_detects_players_and_ball_in_one_job(match, fake_models) -> None:
    detect = _run(match, "detect")
    # Play = 4 s before to 3 s after the sighting: frames 0–175 of 400.
    # DE: Spiel = 4 s vor bis 3 s nach der Sichtung: Frames 0–175 von 400.
    assert json.loads((match.folder / "play.json").read_text())["play"] == [[0, 175]]
    assert fake_models == {
        "play": 80,
        # Twice: whole picture and far half. DE: Zweimal: ganzes Bild und hintere Hälfte.
        "person": 2 * FrameSchedule(2, ((0, 175),), 4).count(400),
        "ball": 176,
    }
    assert "play 44%" in detect.stage and "PyTorch" in detect.stage

    ball = _run(match, "ball")
    assert fake_models["ball"] == 176  # nothing searched twice
    assert "/176 frames" in ball.stage

    # "Знайти м'яч" on its own searches again, but knows where play is.
    # DE: "Знайти м'яч" allein sucht neu, kennt aber schon die Spielphasen.
    _run(match, "ball")
    assert fake_models["ball"] == 352
    assert fake_models["play"] == 80


@pytest.mark.parametrize("source", ["manual", "edited"])
def test_eco_keeps_entered_rallies_and_whole_trainings(match, fake_models, source) -> None:
    match.db.add(Rally(video_id=match.video.id, frame_start=300, frame_end=340, source=source))
    match.db.commit()
    _run(match, "detect")
    assert fake_models["ball"] == 176 + (340 + 50) - (300 - 50) + 1

    match.event.kind = "training"
    match.db.commit()
    fake_models.update(play=0, ball=0)
    job = _run(match, "detect")
    assert (fake_models["play"], fake_models["ball"]) == (0, 400)
    assert "whole video" in job.stage


def test_eco_without_calibration_looks_at_everything(match, fake_models) -> None:
    match.db.delete(match.db.scalar(select(Calibration)))
    match.db.commit()
    _run(match, "detect")
    assert fake_models == {"play": 0, "person": 200, "ball": 400}


# --- benchmark ------------------------------------------------------------------------


def test_benchmark_compares_with_the_first_preset() -> None:
    from volleytrack.worker.benchmark import Outcome, found_share, summary_lines

    def people(boxes: list[tuple[int, float]]) -> Rows:
        return Rows.of(
            [
                {"frame_idx": f, "x1": x, "y1": 0.0, "x2": x + 50, "y2": 100.0, "conf": 0.8}
                for f, x in boxes
            ]
        )

    reference = people([(0, 0), (0, 200), (1, 0), (2, 0), (2, 200)])
    other = people([(0, 2), (2, 1), (2, 201)])
    assert found_share(reference, other) == pytest.approx(3 / 4)
    lines = summary_lines(
        [
            Outcome("accurate", 300.0, 0.0, "PyTorch", reference, 50, [70, 80], [60.0]),
            Outcome("eco", 100.0, 20.0, "TensorRT", other, 45),
        ],
        clip_s=60.0,
    )
    assert lines[1].split()[:6] == ["accurate", "300", "s", "0", "s", "7.5"]
    assert "2.5 h" in lines[2] and "75%" in lines[2] and "45" in lines[2]
