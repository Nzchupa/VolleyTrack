"""Serve speed from a drawn flight with air drag (SPEC §5.8c).

DE: Aufschlagtempo aus einem gezeichneten Flug mit Luftwiderstand.
"""

from __future__ import annotations

import numpy as np
import pytest

from volleytrack.cv.flight import Camera
from volleytrack.cv.geometry import CourtMap
from volleytrack.cv.serve_speed import DRAG_PER_M, fly, measure_serve, serve_speed

FPS = 30.0
WIDTH = 1920.0


def camera_at(x: float, y: float, z: float) -> Camera:
    centre = np.array([x, y, z])
    ahead = np.array([4.5, 9.0, 1.0]) - centre
    ahead /= np.linalg.norm(ahead)
    right = np.cross(ahead, [0, 0, 1.0])
    right /= np.linalg.norm(right)
    turn = np.stack([right, np.cross(ahead, right), ahead])
    k = np.array([[1000.0, 0, 960], [0, 1000.0, 540], [0, 0, 1]])
    return Camera(k @ np.column_stack([turn, -turn @ centre]), centre, 0.0)


def flight(camera, start, speed, until_s, *, drag=DRAG_PER_M, noise_px=2.0, seed=1):
    times = np.arange(1, int(until_s * FPS)) / FPS
    places = fly(np.array(start), np.array(speed), drag, times)
    pixels = camera.project(places) + np.random.default_rng(seed).normal(
        0, noise_px, (len(times), 2)
    )
    end = fly(np.array(start), np.array(speed), drag, np.array([until_s]))[0]
    return times, pixels, end


SERVES = {
    "far float": ((3.0, 18.5, 2.5), (1.5, -16.0, 3.0), 1.0, 1),
    "near jump serve": ((6.0, -0.5, 3.0), (-1.0, 23.0, 0.5), 0.72, 0),
    "near lob": ((5.0, -0.5, 2.0), (0.5, 12.0, 6.5), 1.45, 0),
}


@pytest.mark.parametrize("name", SERVES)
@pytest.mark.parametrize("place", [(-2.6, -2.2, 2.3), (4.5, -9.0, 5.0), (-5.0, 9.0, 3.0)])
def test_speed_at_the_hand(name, place) -> None:
    start, speed, until_s, side = SERVES[name]
    camera = camera_at(*place)
    times, pixels, end = flight(camera, start, speed, until_s)
    found = serve_speed(
        times,
        pixels,
        camera,
        width_px=WIDTH,
        contact_s=0.0,
        arrival_s=until_s,
        side=side,
        server_m=(start[0] + 0.3, start[1] - 0.3),
        receiver_m=(end[0] - 0.3, end[1] + 0.4),
    )
    assert found is not None
    truth = float(np.linalg.norm(speed))
    assert found.speed_mps == pytest.approx(truth, rel=0.1)
    assert abs(found.speed_mps - truth) < 2.5 * found.error_mps


def test_drag_makes_the_ball_slower_on_the_way() -> None:
    places = fly(np.zeros(3), np.array([0, 20.0, 3.0]), DRAG_PER_M, np.array([0.0, 0.1, 0.9, 1.0]))
    assert places[1, 1] / 0.1 == pytest.approx(20, rel=0.03)
    assert (places[3, 1] - places[2, 1]) / 0.1 < 16
    free = fly(np.zeros(3), np.array([0, 20.0, 3.0]), 0.0, np.array([1.0]))[0]
    assert free == pytest.approx([0, 20, 3 - 9.81 / 2], abs=1e-6)


def test_no_speed_from_too_little_or_wrong_sightings() -> None:
    camera = camera_at(-2.6, -2.2, 2.3)
    start, speed, until_s, side = SERVES["far float"]
    times, pixels, _ = flight(camera, start, speed, until_s)
    known = {"width_px": WIDTH, "contact_s": 0.0, "arrival_s": until_s, "side": side}
    assert serve_speed(times[:5], pixels[:5], camera, **known) is None
    # Sightings all over the picture. DE: Sichtungen quer durchs Bild.
    noise = np.random.default_rng(3).uniform((0, 0), (1920, 1080), (len(times), 2))
    assert serve_speed(times, noise, camera, **known) is None


def test_serve_of_a_rally() -> None:
    camera = camera_at(-2.6, -2.2, 2.3)
    court = CourtMap(np.linalg.inv(camera.matrix[:, [0, 1, 3]]))
    start, speed, until_s, _ = SERVES["far float"]
    times, pixels, end = flight(camera, start, speed, until_s)
    times = times + 5.0
    known = {"fps": 100.0, "width_px": WIDTH}

    def touch(kind, t_s, x_m, y_m):
        where = {"frame": round(100 * t_s), "stand_m": [x_m, y_m], "z_m": 2.5}
        return {"kind": kind, "track_no": 3, "confidence": 0.9, **where}

    def play(*touches, ending=None):
        return {"touches": list(touches), "ending": ending}

    serve = touch("serve", 5.0, *start[:2])
    reception = touch("reception", 5.0 + until_s, *end[:2])
    result = measure_serve(play(serve, reception), times, pixels, court, camera, **known)
    assert result is not None
    assert result[0] is serve
    assert result[1].speed_mps == pytest.approx(np.linalg.norm(speed), rel=0.1)

    # Nobody touched it any more: an ace, held by the place where it landed.
    # DE: Niemand berührte ihn mehr: ein Ass, gehalten durch den Landeort.
    start, speed = (6.0, -0.5, 2.8), (-0.5, 20.0, 2.0)
    down = next(
        t
        for t in np.arange(0.5, 2, 0.01)
        if fly(np.array(start), np.array(speed), DRAG_PER_M, np.array([t]))[0, 2] < 0.105
    )
    times, pixels, end = flight(camera, start, speed, down)
    served = touch("serve", 0.0, *start[:2])
    ending = {"frame": round(100 * down), "x_m": end[0], "y_m": end[1]}
    ace = measure_serve(play(served, ending=ending), times, pixels, court, camera, **known)
    assert ace is not None
    assert ace[1].speed_mps == pytest.approx(np.linalg.norm(speed), rel=0.1)

    assert measure_serve(play(served), times, pixels, court, camera, **known) is None
    assert measure_serve(play(), times, pixels, court, camera, **known) is None
    # A dig called a serve, and one nobody was seen to hit.
    # DE: Eine als Aufschlag benannte Abwehr und einer ohne gesehenen Schläger.
    for change in ({"z_m": 0.4}, {"stand_m": None}):
        odd = play({**serve, **change}, reception)
        assert measure_serve(odd, times, pixels, court, camera, **known) is None
    assert measure_serve(play(reception), times, pixels, court, camera, **known) is None
