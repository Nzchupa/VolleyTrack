"""Recognising players by looks and number: cutting, grouping, sides, and the worker step.

DE: Spieler an Aussehen und Nummer erkennen: Schneiden, Gruppieren, Netzseite, Worker-Schritt.
"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from volleytrack.cv import appearance as ap
from volleytrack.cv.jersey import END, FIRST_DIGIT, combine, number_of
from volleytrack.cv.recognise import (
    NEVER,
    Person,
    _settle,
    group_players,
    known_players,
    sides_by_look,
)
from volleytrack.cv.rows import Rows

FPS = 10.0
COLORS = {"red": (40, 40, 220), "blue": (220, 60, 30), "green": (40, 200, 40), "grey": (90, 90, 90)}


def token(digit: int) -> int:
    return FIRST_DIGIT + digit


def test_number_of_accepts_only_jersey_numbers() -> None:
    assert number_of([token(1), token(7), END], [0.9, 0.8, 0.5]) == (17, pytest.approx(0.36))
    assert number_of([token(3), END, token(5)], [0.9, 0.9, 0.1]) == (3, pytest.approx(0.81))
    letter = 20
    for tokens in ([letter, END, END], [token(0), token(7), END], [token(1)] * 3, [END] * 3):
        assert number_of(tokens, [0.9] * 3) is None


def test_parts_that_disagree_are_less_sure() -> None:
    assert combine([None, None]) is None
    assert combine([(12, 0.9), None]) == (12, pytest.approx(0.9))
    assert combine([(12, 0.9), (12, 0.6)]) == (12, pytest.approx(0.9))
    number, chance = combine([(12, 0.9), (2, 0.8)]) or (0, 0.0)
    assert number == 12 and chance < 0.5


def keypoints(x1: float, x2: float, top: float, bottom: float, conf: float = 0.9) -> np.ndarray:
    kp = np.zeros((17, 3), dtype=np.float32)
    kp[:, 2] = conf
    kp[[5, 11]] = [[x1, top, conf], [x1, bottom, conf]]
    kp[[6, 12]] = [[x2, top, conf], [x2, bottom, conf]]
    return kp


def test_torso_only_from_people_facing_or_turning_their_back() -> None:
    frame = np.zeros((200, 200, 3), np.uint8)
    crop = ap.torso_crop(frame, keypoints(60, 100, 50, 110))
    assert crop is not None and 60 <= crop.shape[0] <= 66 and 40 <= crop.shape[1] <= 52
    assert ap.torso_crop(frame, keypoints(60, 70, 50, 110)) is None  # sideways
    assert ap.torso_crop(frame, keypoints(60, 70, 50, 62)) is None  # too small
    assert ap.torso_crop(frame, keypoints(60, 100, 50, 110, conf=0.1)) is None  # not seen


def test_covered_share_counts_only_people_in_front() -> None:
    back, front, alone = [0, 0, 10, 20], [5, 10, 15, 30], [50, 0, 60, 20]
    share = ap.covered_share(np.array([back, front, alone], dtype=float))
    assert share.tolist() == [pytest.approx(0.25), 0.0, 0.0]


class ColorEncoder:
    """Stands in for the network: the picture's mean colour, plus a little of its layout."""

    def encode(self, crops: list[np.ndarray]) -> np.ndarray:
        small = [cv2.resize(c, (4, 4), interpolation=cv2.INTER_AREA).reshape(-1) for c in crops]
        out = np.array(small, dtype=np.float32) + 1.0
        return out / np.linalg.norm(out, axis=1, keepdims=True)


class NoReader:
    def read(self, crops: list[np.ndarray]) -> list[tuple[int, float] | None]:
        return [None] * len(crops)


def write_footage(folder: Path, frames: int = 128, swap_at: int = 64) -> tuple[Path, Path]:
    """Four people standing apart; tracks 1 and 2 swap red and blue at ``swap_at``.

    DE: Vier Personen; Track 1 und 2 vertauschen ab ``swap_at`` Rot und Blau.
    """
    rng = np.random.default_rng(1)
    video, tracks = folder / "proxy.mp4", folder / "tracks_raw.parquet"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter.fourcc(*"mp4v"), FPS, (320, 160))
    rows = []
    for f in range(frames):
        image = np.full((160, 320, 3), 200, np.uint8)
        image = cv2.add(image, rng.integers(0, 12, image.shape, dtype=np.uint8))
        people = ["red", "blue", "green", "grey"]
        if f >= swap_at:
            people[:2] = ["blue", "red"]
        for no, name in enumerate(people, start=1):
            x = 80 * (no - 1) + 20 + int(rng.integers(-2, 3))
            cv2.rectangle(image, (x, 40), (x + 30, 130), COLORS[name], -1)
            box = {"x1": float(x), "y1": 40.0, "x2": x + 30.0, "y2": 130.0, "conf": 0.9}
            kp = keypoints(x + 4, x + 26, 55, 90).reshape(-1).tolist()
            rows.append({"frame_idx": f, "t_s": f / FPS, "track_no": no, **box, "kp": kp})
        writer.write(image)
    writer.release()
    pq.write_table(pa.Table.from_pylist(rows), tracks)
    return video, tracks


def look(video: Path, tracks: Path, **kwargs) -> ap.Looks | None:
    return ap.look_at_tracks(
        video, tracks, fps=FPS, encoder=ColorEncoder(), reader=NoReader(), **kwargs
    )


def test_track_is_cut_where_the_person_changes(tmp_path) -> None:
    video, tracks = write_footage(tmp_path)
    looks = look(video, tracks)
    assert looks is not None
    assert ap.split_tracks_file(tracks, looks, fps=FPS) == 2
    table = pq.read_table(tracks)
    frame, no = (table.column(c).to_numpy() for c in ("frame_idx", "track_no"))
    x = table.column("x1").to_numpy()
    left = no[x < 80]
    assert set(left[frame[x < 80] < 61]) == {1}
    after = set(left[frame[x < 80] >= 67])
    assert len(after) == 1 and after.isdisjoint({1, 2, 3, 4})
    assert set(no[x > 160]) == {3, 4}

    # Red is recognised in both pieces, although they lie on different places.
    # DE: Rot wird in beiden Stücken erkannt, obwohl sie an verschiedenen Orten liegen.
    found = ap.summarise(looks)
    second = set(no[(x >= 80) & (x < 160)]) - {2}
    red, blue = found[1].look, found[2].look
    red_again = found[second.pop()].look
    assert red_again @ red > 0.8 > 0.0 > red_again @ blue

    path = tmp_path / "looks.parquet"
    ap.write_looks(looks, path)
    back = ap.read_looks(path)
    assert back is not None
    for name in ("frame_idx", "track_no", "look", "weight", "number", "chance"):
        np.testing.assert_allclose(getattr(back, name), getattr(looks, name))
    assert ap.read_looks(tmp_path / "none.parquet") is None


def test_too_little_to_learn_from_gives_no_looks(tmp_path) -> None:
    assert look(*write_footage(tmp_path, frames=20)) is None


def test_looking_can_be_stopped(tmp_path) -> None:
    class Stop(Exception):
        pass

    def stop(_done: int, _total: int) -> None:
        raise Stop

    with pytest.raises(Stop):
        look(*write_footage(tmp_path), progress_callback=stop)


def test_a_long_gap_cuts_a_track_without_any_look() -> None:
    frames = np.array([0, 1, 2, 30, 31])
    empty = np.zeros(0, dtype=np.int64)
    looks = ap.Looks(empty, empty, np.zeros((0, 32)), np.zeros(0), empty, np.zeros(0))
    rows, _ = ap.split_tracks(frames, np.full(5, 7), looks, fps=FPS)
    assert rows.tolist() == [7, 7, 7, 8, 8]


def test_a_leap_cuts_only_together_with_a_change_of_look() -> None:
    n = 24
    frames = np.arange(n) * 2
    x = np.where(np.arange(n) < n // 2, 100.0, 160.0)  # 6 m to the side in one step
    tracks = Rows.of(
        [
            {"frame_idx": int(f), "track_no": 1, "x1": v, "y1": 0.0, "x2": v + 10, "y2": 50.0}
            for f, v in zip(frames, x, strict=True)
        ]
    )
    court = np.diag([0.1, 0.1, 1.0])  # ten pixels are a metre (DE: zehn Pixel sind ein Meter)

    def cuts(similarity: float) -> tuple[int, int]:
        vectors = np.zeros((n, ap.LOOK_DIMS), dtype=np.float32)
        vectors[: n // 2, 0] = 1.0
        vectors[n // 2 :, :2] = [similarity, np.sqrt(1 - similarity**2)]
        nobody = np.zeros(n, dtype=np.int64)
        looks = ap.Looks(frames, nobody + 1, vectors, np.ones(n), nobody, np.zeros(n))
        leaps = ap.near_leaps(tracks, looks, court, fps=FPS)
        assert leaps.any() and not leaps[:5].any() and not leaps[-5:].any()
        without, _ = ap.split_tracks(frames, nobody + 1, looks, fps=FPS)
        with_leap, _ = ap.split_tracks(frames, nobody + 1, looks, fps=FPS, leaps=leaps)
        return len(set(without)) - 1, len(set(with_leap)) - 1

    assert cuts(0.9) == (0, 0)  # hidden feet (DE: verdeckte Füße)
    assert cuts(0.5) == (0, 1)  # rather alike team mates (DE: recht ähnliche Mitspieler)
    assert cuts(0.0) == (1, 1)


# --- grouping -----------------------------------------------------------------------------


def person_look(who: int, numbers: dict[int, float] | None = None, seen: float = 20.0):
    vector = np.full(ap.LOOK_DIMS, 0.02, dtype=np.float32)
    vector[who] = 1.0
    return ap.TrackLook(vector / np.linalg.norm(vector), seen, numbers or {})


def person(no: int, t0: float, t1: float, who: int | None, at=(4.0, 4.0), **kwargs) -> Person:
    looks = None if who is None else person_look(who, kwargs.pop("numbers", None))
    return Person(no, t0, t1, at, kwargs.pop("to", at), t1 - t0, looks, **kwargs)


def as_sets(groups) -> list[set[int]]:
    return sorted((set(g.track_nos) for g in groups), key=min)


def test_players_are_told_apart_after_crossing() -> None:
    # Both reappear where the other one vanished (DE: beide tauchen am Platz des anderen auf).
    people = [
        person(1, 0, 10, who=0, at=(3, 4)),
        person(2, 0, 10, who=1, at=(6, 4)),
        person(3, 11, 20, who=1, at=(3, 4)),
        person(4, 11, 20, who=0, at=(6, 4)),
    ]
    assert as_sets(group_players(people, 6)) == [{1, 4}, {2, 3}]


def test_number_beats_similar_looks_and_names_the_group() -> None:
    people = [
        person(1, 0, 10, who=0, numbers={7: 5.0}),
        person(2, 0, 10, who=0, numbers={12: 5.0}),
        person(3, 20, 30, who=0, numbers={12: 4.0}),
        person(4, 20, 30, who=0, numbers={7: 4.0, 1: 0.6}),
    ]
    groups = group_players(people, 6)
    assert as_sets(groups) == [{1, 4}, {2, 3}]
    assert {frozenset(g.track_nos): g.number for g in groups} == {
        frozenset({1, 4}): 7,
        frozenset({2, 3}): 12,
    }


def test_unsure_number_is_not_shown() -> None:
    few = [person(1, 0, 10, who=0, numbers={7: 1.5})]
    mixed = [person(1, 0, 10, who=0, numbers={7: 5.0, 1: 4.0})]
    assert group_players(few, 6)[0].number is None
    assert group_players(mixed, 6)[0].number is None


def test_a_substitute_with_a_sure_number_gets_an_own_group() -> None:
    people = [person(i + 1, 0, 50, who=i, numbers={i + 1: 9.0}) for i in range(6)]
    people.append(person(20, 60, 90, who=9, numbers={20: 9.0}))
    people.append(person(21, 60, 61, who=None, at=(4, 4)))  # a stray box, seen by nobody
    groups = group_players(people, 6)
    assert {g.number for g in groups} == {1, 2, 3, 4, 5, 6, 20}


def test_two_clicked_players_never_share_a_group() -> None:
    people = [
        person(1, 0, 5, who=0, pin="0:a"),
        person(2, 6, 10, who=0, pin="0:b"),
        person(3, 11, 15, who=0),
    ]
    groups = as_sets(group_players(people, 1))
    assert not any({1, 2} <= group for group in groups)


def test_a_known_player_off_the_court_is_kept_and_the_bench_is_not() -> None:
    inside = [person(1, 0, 10, who=0), person(2, 0, 30, who=1), person(3, 14, 30, who=0)]
    edge = [person(8, 11, 13, who=0, at=(4, -4)), person(9, 0, 30, who=5, at=(12, 4))]
    assert known_players(inside, edge) == {8}
    assert known_players(inside, []) == set()


def test_a_player_far_behind_the_end_line_is_kept_and_a_team_mate_on_the_bench_is_not() -> None:
    inside = [
        person(1, 0, 5, who=0, at=(4, 15)),
        person(2, 6, 10, who=0, at=(4, 15)),
        person(3, 0, 10, who=1, at=(6, 15)),
    ]
    edge = [
        person(7, 11, 15, who=0, at=(4, 27)),  # feet a few pixels off (DE: Füße leicht daneben)
        person(8, 0, 30, who=1, at=(12, 15)),
        person(9, 11, 15, who=6, at=(4, 27)),
    ]
    for one in edge:
        one.court_s = 0.0
    assert known_players(inside, edge) == {7}


def test_a_track_left_over_moves_the_others_and_gets_a_place() -> None:
    # 3 fits only next to 1, but 2 sits there; 2 fits the second place as well.
    # DE: 3 passt nur zu 1, dort sitzt aber 2; 2 passt auch auf den zweiten Platz.
    score = np.zeros((4, 4))
    score[0, 1] = 2.0
    score[0, 2] = 3.0
    score[1, 2] = score[0, 3] = score[2, 3] = NEVER
    score[1, 3] = 1.0
    score += score.T
    label = np.array([0, 0, -1, 1])
    free = np.zeros(4, dtype=bool)
    assert _settle(score, label, np.full(4, 5.0), free).tolist() == [0, 1, 0, 1]
    # A clicked player is never pushed out (DE: ein angeklickter Spieler bleibt immer).
    clicked = np.array([False, True, False, False])
    assert _settle(score, label, np.full(4, 5.0), clicked).tolist() == [0, 0, -1, 1]


def test_player_at_the_net_keeps_the_side_of_the_team() -> None:
    def ys(value: float) -> np.ndarray:
        return np.full(20, value)

    people, near, y_m = [], {}, {}
    for no in range(1, 13):
        is_near = no <= 6
        people.append(person(no, 0, 10, who=no))
        near[no], y_m[no] = is_near, ys(4.0 if is_near else 14.0)
    # Player 2 of the near team, a little over the net line (DE: knapp über der Netzlinie).
    people.append(person(30, 12, 20, who=2))
    near[30], y_m[30] = False, ys(9.3)
    fixed = sides_by_look(people, near, y_m)
    assert fixed[30]
    assert {no: bool(side) for no, side in fixed.items() if no != 30} == {
        no: no <= 6 for no in range(1, 13)
    }


# --- worker -------------------------------------------------------------------------------


def test_worker_step_never_breaks_tracking(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    from volleytrack.core.config import get_settings
    from volleytrack.core.storage import LocalStorage
    from volleytrack.cv.edits import replay
    from volleytrack.services import demo
    from volleytrack.services import looks as service

    monkeypatch.setenv("PLAYER_LOOKS", "true")
    monkeypatch.setattr(demo, "is_demo", lambda *_: False)
    get_settings.cache_clear()
    storage = LocalStorage(tmp_path)
    video = SimpleNamespace(storage_dir="v", fps=FPS)
    folder = storage.path_for("v")
    folder.mkdir(parents=True)
    _, tracks = write_footage(folder)
    before = tracks.read_bytes()

    class Cancelled(Exception):
        pass

    def step(progress=lambda *_: None):
        return service.look_at_people(
            storage, video, tracks, None, stop=Cancelled, progress=progress
        )

    def offline(_folder):
        raise OSError("no network")

    try:
        monkeypatch.setattr(service, "load_networks", offline)
        assert step() == (None, 0)
        assert tracks.read_bytes() == before

        monkeypatch.setattr(service, "load_networks", lambda _f: (ColorEncoder(), NoReader()))

        def cancel(*_):
            raise Cancelled

        with pytest.raises(Cancelled):
            step(cancel)
        assert tracks.read_bytes() == before

        looks, cuts = step()
        assert cuts == 2 and looks is not None
        service.save_looks(storage, video, looks)
        # The owner's split moves the looks to the new track too.
        # DE: Ein Schnitt des Besitzers nimmt auch das Aussehen mit.
        state = replay([{"op": "split", "track_no": 3, "frame_idx": 64, "new_track_no": 99}])
        assert {3, 99} <= set(service.track_looks(storage, video, state))
        service.save_looks(storage, video, None)
        assert service.track_looks(storage, video, replay([])) == {}
    finally:
        get_settings.cache_clear()


def test_half_a_number_does_not_contradict_the_whole_one() -> None:
    from volleytrack.cv.jersey import best_number, contradict

    assert best_number({17: 10.0, 7: 8.0}) == (17, 10.0, 1.0)
    assert best_number({7: 30.0, 17: 1.0})[0] == 7
    assert best_number({}) == (0, 0.0, 0.0)
    assert not contradict(17, 7) and not contradict(1, 17) and not contradict(5, 5)
    assert contradict(17, 71) and contradict(17, 5) and contradict(3, 5)


def test_same_number_may_overlap_a_little() -> None:
    def pair(*numbers: dict[int, float]) -> list[Person]:
        first, second = numbers
        return [
            person(1, 0, 10, who=0, numbers=first),
            person(2, 9.4, 20, who=0, numbers=second),
        ]

    assert as_sets(group_players(pair({20: 9.0}, {20: 9.0}), 6)) == [{1, 2}]
    assert as_sets(group_players(pair({}, {}), 6)) == [{1}, {2}]
