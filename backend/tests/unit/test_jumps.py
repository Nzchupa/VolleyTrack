"""Jump heights from drawn skeletons (SPEC §5.7b). DE: Sprunghöhen aus gezeichneten Skeletten."""

from __future__ import annotations

import numpy as np
import pytest

from volleytrack.cv.flight import GRAVITY_MPS2, camera_from_court
from volleytrack.cv.geometry import CourtMap
from volleytrack.cv.jumps import find_jumps

FPS = 30.0
SIZE = (1920, 1080)
HIP_M, ANKLE_M = 0.95, 0.08


@pytest.fixture(scope="module")
def view():
    """A camera 4 m up behind the near left corner, as the calibration would give it."""
    centre = np.array([-3.0, -6.0, 4.0])
    ahead = np.array([4.5, 9.0, 0.5]) - centre
    ahead /= np.linalg.norm(ahead)
    right = np.cross(ahead, [0, 0, 1.0])
    right /= np.linalg.norm(right)
    turn = np.stack([right, np.cross(ahead, right), ahead])
    k = np.array([[1100.0, 0, SIZE[0] / 2], [0, 1100.0, SIZE[1] / 2], [0, 0, 1]])
    matrix = k @ np.column_stack([turn, -turn @ centre])
    court = CourtMap(np.linalg.inv(matrix[:, [0, 1, 3]]))
    return court, camera_from_court(court, *SIZE)


def skeletons(camera, floor, hip, ankle, *, stride=1, noise_px=0.0, seed=0) -> list[dict]:
    """Rows of one person from floor places (n, 2) and heights of hips and ankles (n,)."""
    rng = np.random.default_rng(seed)
    rows = []
    for frame in range(0, len(floor), stride):
        kp = np.zeros((17, 3))
        for joints, z in (((11, 12), hip[frame]), ((15, 16), ankle[frame])):
            for joint, side in zip(joints, (-0.12, 0.12), strict=True):
                spot = camera.project([floor[frame, 0] + side, floor[frame, 1], z])[0]
                kp[joint] = [*(spot + rng.normal(0, noise_px, 2)), 0.9]
        rows.append({"frame_idx": frame, "track_id": "7", "kp": kp.ravel()})
    return rows


def jumping(height_m: float, *, start=(4.0, 7.0), end=(4.4, 7.8), top_frame=120, frames=240):
    """Standing, a crouch, a jump that raises the hips by ``height_m``, standing."""
    t = (np.arange(frames) - top_frame) / FPS
    half = np.sqrt(2 * height_m / GRAVITY_MPS2)
    rise = height_m - 0.5 * GRAVITY_MPS2 * t**2
    air = np.abs(t) < half
    crouch = np.exp(-(((np.abs(t) - half - 0.15) / 0.08) ** 2)) * 0.25
    hip = HIP_M + np.where(air, rise, -crouch)
    # In the air the knees bend: the ankles rise more than the hips.
    ankle = ANKLE_M + np.where(air, 1.3 * rise, 0.0)
    share = np.clip((t + half) / (2 * half), 0, 1)[:, None]
    return np.array(start) + share * (np.array(end) - np.array(start)), hip, ankle


@pytest.mark.parametrize("stride", [1, 2])
@pytest.mark.parametrize("height_m", [0.35, 0.55, 0.8])
@pytest.mark.parametrize("place", [((4.0, 7.0), (4.4, 7.8)), ((6.0, 12.5), (5.8, 11.0))])
def test_height_of_a_jump(view, stride, height_m, place) -> None:
    court, camera = view
    body = jumping(height_m, start=place[0], end=place[1])
    rows = skeletons(camera, *body, stride=stride, noise_px=1.0)
    jumps = find_jumps(rows, court, camera, fps=FPS)
    assert len(jumps) == 1
    jump = jumps[0]
    assert jump.height_m == pytest.approx(height_m, abs=0.09)
    assert abs(jump.height_m - height_m) < 2.5 * jump.error_m
    assert abs(jump.frame_idx - 120) <= 3
    assert (jump.x_m, jump.y_m) == pytest.approx(np.mean(place, axis=0), abs=0.5)
    assert jump.track_id == "7"


def test_running_squatting_and_hopping_are_no_jumps(view) -> None:
    court, camera = view
    t = np.arange(300) / FPS
    path = np.column_stack([2 + 0.5 * np.sin(t), 2 + 1.2 * t])
    steps = HIP_M + 0.05 * np.sin(2 * np.pi * 2.8 * t)
    squats = HIP_M - 0.25 * (1 - np.cos(2 * np.pi * 0.6 * t))
    feet = np.full(300, ANKLE_M)
    for floor, hip in ((path, steps), (np.full((300, 2), 5.0), squats)):
        rows = skeletons(camera, floor, hip, feet, noise_px=1.5)
        assert find_jumps(rows, court, camera, fps=FPS) == []
    assert find_jumps(skeletons(camera, *jumping(0.1)), court, camera, fps=FPS) == []


def test_two_jumps_in_a_row_and_a_hidden_one(view) -> None:
    court, camera = view
    first, second = jumping(0.5, top_frame=100), jumping(0.6, top_frame=145)
    floor = np.where(np.arange(240)[:, None] < 122, first[0], second[0] + first[0][-1] - (4.0, 7.0))
    hip = np.where(np.arange(240) < 122, first[1], second[1])
    ankle = np.where(np.arange(240) < 122, first[2], second[2])
    rows = skeletons(camera, floor, hip, ankle)
    found = find_jumps(rows, court, camera, fps=FPS)
    assert [round(j.height_m, 1) for j in found] == [0.5, 0.6]
    # Half of the second jump not seen (DE: der halbe zweite Sprung verdeckt).
    hidden = [r for r in rows if not 136 <= r["frame_idx"] <= 150]
    assert len(find_jumps(hidden, court, camera, fps=FPS)) == 1


def test_a_track_that_breaks_in_the_air(view) -> None:
    court, camera = view
    rows = skeletons(camera, *jumping(0.6), noise_px=1.0)
    whole = find_jumps(rows, court, camera, fps=FPS)[0]
    # Landing never seen: still a jump, with a larger error (DE: Landung nie gesehen).
    cut = [r for r in rows if r["frame_idx"] <= 128]
    alone = find_jumps(cut, court, camera, fps=FPS)
    assert len(alone) == 1
    assert abs(alone[0].height_m - 0.6) < 2 * alone[0].error_m
    assert alone[0].error_m > whole.error_m
    # Going on as another track of the same player (DE: weiter als anderer Track).
    parts = [{**r, "track_id": "7" if r["frame_idx"] <= 122 else "9"} for r in rows]
    joined = find_jumps(parts, court, camera, fps=FPS, person_of={"7": "slot:A1", "9": "slot:A1"})
    assert [j.track_id for j in joined] == ["7"]
    assert joined[0].height_m == pytest.approx(whole.height_m, abs=0.01)


def test_without_skeletons_there_is_nothing(view) -> None:
    court, camera = view
    assert find_jumps([], court, camera, fps=FPS) == []
    assert find_jumps([{"frame_idx": 0, "track_id": "1"}], court, camera, fps=FPS) == []
    rows = [{"frame_idx": f, "track_id": "1", "kp": None} for f in range(60)]
    assert find_jumps(rows, court, camera, fps=FPS) == []
