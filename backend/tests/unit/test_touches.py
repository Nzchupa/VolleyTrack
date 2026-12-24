"""Ball flight in metres, touches, their names and the end of a rally (SPEC §5.8b).

A whole rally is simulated in metres, seen by a camera in the corner of the hall, and must be
read back from the picture alone.
DE: Ein ganzer Ballwechsel wird in Metern simuliert, von einer Kamera in der Hallenecke gesehen
und muss allein aus dem Bild zurückgelesen werden.
"""

from __future__ import annotations

import numpy as np
import pytest

from volleytrack.cv import drawn_match
from volleytrack.cv.drawn_match import STAND, calibration_points
from volleytrack.cv.flight import GRAVITY_MPS2, camera_from_court, find_flights
from volleytrack.cv.geometry import COURT_POINTS, fit_court
from volleytrack.cv.rules import Contact, Person, read_rally
from volleytrack.cv.touches import PeopleIndex, ball_gap, rally_touches

W, H = 1920.0, 1080.0
FPS = 30.0
CENTRE = np.array([11.0, -6.0, 4.5])


def _matrix(centre=CENTRE, target=(4.0, 9.0, 1.5), focal=1150.0) -> np.ndarray:
    forward = np.asarray(target) - centre
    forward /= np.linalg.norm(forward)
    # x to the right, y away, z up is right-handed: the picture's x axis is forward × up.
    right = np.cross(forward, [0, 0, 1.0])
    right /= np.linalg.norm(right)
    rotation = np.stack([right, np.cross(forward, right), forward])
    inner = np.array([[focal, 0, W / 2], [0, focal, H / 2], [0, 0, 1]])
    return inner @ np.column_stack([rotation, -rotation @ centre])


def _project(points) -> np.ndarray:
    points = np.atleast_2d(points)
    seen = np.column_stack([points, np.ones(len(points))]) @ _matrix().T
    return seen[:, :2] / seen[:, 2:]


CORNERS = [(x, y) for x in (0.0, 9.0) for y in (0.0, 6.0, 9.0, 12.0, 18.0)]
COURT = fit_court(
    _project([(x, y, 0.0) for x, y in CORNERS]).tolist(), CORNERS, width=int(W), height=int(H)
).court


def _fly(nodes, noise_px=1.0, seed=0, project=_project):
    """Sightings of a ball that flies freely from node to node ``(t_s, x, y, z)``."""
    rng = np.random.default_rng(seed)
    nodes = np.asarray(nodes, dtype=float)
    times = np.arange(np.ceil(nodes[0, 0] * FPS), nodes[-1, 0] * FPS + 1e-6) / FPS
    places = []
    for t in times:
        k = min(int(np.searchsorted(nodes[:, 0], t, "right")) - 1, len(nodes) - 2)
        (t0, *a), (t1, *b) = nodes[k], nodes[k + 1]
        share = (t - t0) / (t1 - t0)
        place = (1 - share) * np.array(a) + share * np.array(b)
        place[2] -= 0.5 * GRAVITY_MPS2 * (t - t0) * (t - t1)
        places.append(place)
    pixels = project(places) + rng.normal(0, noise_px, (len(times), 2))
    return times, pixels


def _people(*players, project=_project):
    """Players ``(track, x, y, reach)`` who stand there all the time, hands at ``reach`` metres."""

    def people_at(_t_s, pixel):
        found = []
        for track, x, y, reach in players:
            feet, hands = project([(x, y, 0.0), (x, y, reach)])
            height = float(np.linalg.norm(feet - hands)) * 1.9 / reach
            gap = float(np.linalg.norm(hands - pixel)) / height
            if gap < 0.6:
                found.append(Person(track, x, y, gap, height, int(y >= 9.0)))
        return found

    return people_at


def _read(nodes, players, **kwargs):
    times, pixels = _fly(nodes, **kwargs)
    return rally_touches(times, pixels, COURT, width_px=W, height_px=H, people_at=_people(*players))


SERVE = (0.0, 2.0, -0.3, 2.6)
RECEPTION = (1.2, 4.0, 13.5, 0.8)
SET = (2.5, 6.0, 9.8, 2.1)
ATTACK = (3.6, 2.0, 9.7, 2.8)
PLAYERS = [
    (1, 2.0, -0.4, 2.6),
    (11, 4.0, 13.6, 0.8),
    (12, 6.0, 9.9, 2.1),
    (13, 2.0, 9.8, 2.8),
    (2, 2.4, 8.7, 2.6),
    (3, 5.0, 4.0, 0.8),
]


def test_the_camera_follows_from_the_floor() -> None:
    camera = camera_from_court(COURT, W, H)
    assert camera is not None
    assert camera.centre == pytest.approx(CENTRE, abs=0.3)
    net = [(0.0, 9.0, 2.43), (9.0, 9.0, 2.43)]
    assert camera.project(net) == pytest.approx(_project(net), abs=6)


def test_a_perfect_calibration_has_a_camera_too() -> None:
    # The refinement once returned NaN for some of these, on some processors for all.
    # DE: Die Verfeinerung lieferte hier manchmal NaN, auf manchen Prozessoren immer.
    rng = np.random.default_rng(1)
    names = calibration_points(STAND)
    marks = [COURT_POINTS[name][:2] for name in names]
    for power in range(3, 12):
        for _ in range(12):
            clicks = np.array(list(names.values())) + rng.normal(0, 10.0**-power, (len(names), 2))
            court = fit_court(clicks.tolist(), marks, width=1280, height=720).court
            camera = camera_from_court(court, 1280, 720)
            assert camera is not None
            assert camera.centre == pytest.approx([4.5, -10.0, 8.0], abs=0.1)


def test_a_flight_is_measured_in_metres() -> None:
    times, pixels = _fly([SERVE, RECEPTION], noise_px=0.5)
    camera = camera_from_court(COURT, W, H)
    flights = find_flights(times, pixels, camera, width_px=W)
    assert len(flights) == 1
    speed = np.linalg.norm(flights[0].speed_at(0.0))
    # 13.8 m in 1.2 s along the floor and 4.4 m/s upwards (DE: samt Steigen).
    assert speed == pytest.approx(np.hypot(13.95 / 1.2, 4.4), rel=0.08)


def test_a_kill_is_read_from_serve_to_floor() -> None:
    touches, ending = _read([SERVE, RECEPTION, SET, ATTACK, (4.0, 5.0, 3.0, 0.105)], PLAYERS)
    assert [t.kind for t in touches] == ["serve", "reception", "set", "attack"]
    assert [t.person.track for t in touches] == [1, 11, 12, 13]
    assert [t.t_s for t in touches] == pytest.approx([0.0, 1.2, 2.5, 3.6], abs=0.06)
    assert touches[-1].speed_mps > 14
    assert min(t.confidence for t in touches) > 0.6
    assert ending.result == "in"
    assert (ending.x_m, ending.y_m) == pytest.approx((5.0, 3.0), abs=0.3)
    assert ending.winner_side == 1


def test_an_attack_beside_the_line_is_out() -> None:
    _, ending = _read([SERVE, RECEPTION, SET, ATTACK, (4.1, -2.5, 3.5, 0.105)], PLAYERS)
    assert (ending.result, ending.winner_side) == ("out", 0)


def test_out_off_the_block_is_a_point_for_the_attack() -> None:
    block = (3.75, 2.3, 8.8, 2.7)
    touches, ending = _read(
        [SERVE, RECEPTION, SET, ATTACK, block, (4.7, -3.5, 5.0, 0.105)], PLAYERS
    )
    assert [t.kind for t in touches] == ["serve", "reception", "set", "attack", "block"]
    assert (ending.result, ending.winner_side) == ("block_out", 1)


def test_a_soft_ball_over_the_net_is_a_tip() -> None:
    dig = (4.6, 5.0, 4.1, 0.8)
    touches, _ = _read([SERVE, RECEPTION, SET, ATTACK, dig, (5.6, 5.5, 7.0, 2.0)], PLAYERS)
    assert [t.kind for t in touches][:5] == ["serve", "reception", "set", "tip", "dig"]


def test_too_little_ball_says_nothing() -> None:
    times, pixels = _fly([SERVE, RECEPTION])
    none = rally_touches(times[:5], pixels[:5], COURT, width_px=W, height_px=H, people_at=_people())
    assert none == ([], None)


def _contact(t_s, y_m, z_m, people, **kwargs) -> Contact:
    still = np.zeros(3)
    given = {"floor_cost": 1e3, "speed_in": still, "speed_out": still, "leaves": still, **kwargs}
    return Contact(t_s, np.array([4.0, y_m, z_m]), people, held_y_m=y_m, **given)


def _person(track, y_m, gap) -> Person:
    return Person(track, 4.0, y_m, gap, 200.0, int(y_m >= 9))


def test_nobody_plays_the_ball_twice_in_a_row() -> None:
    server, passer, setter = _person(1, -0.5, 0.05), _person(11, 13.0, 0.05), _person(12, 12.0, 0.2)
    contacts = [
        _contact(0.0, -0.5, 2.5, [server]),
        _contact(1.2, 13.0, 0.8, [passer]),
        # The passer stands a little closer to the ball, but it cannot be them again.
        _contact(2.4, 12.5, 2.0, [_person(11, 13.0, 0.1), setter]),
    ]
    assert [p.person.track for p in read_rally(contacts).plays] == [1, 11, 12]


def test_a_low_point_somebody_plays_up_is_not_the_floor() -> None:
    down, up = np.array([3.0, -6.0, -7.0]), np.array([1.0, 2.0, 9.0])
    contacts = [
        _contact(0.0, -0.5, 2.5, [_person(1, -0.5, 0.05)]),
        _contact(1.2, 13.0, 0.2, [_person(11, 13.0, 0.1)], floor_cost=-5.0, speed_in=down),
        _contact(2.4, 10.0, 2.0, [_person(12, 10.0, 0.1)]),
    ]
    contacts[1].speed_out = up
    assert read_rally(contacts).floor is None
    bounce = np.array([2.5, -5.0, 5.0])
    contacts[1].speed_out, contacts[1].people, contacts[2].people = bounce, [], []
    assert read_rally(contacts).floor == 1


def _behind_camera():
    """Pictures from a low camera behind the near end line, where depth is nearly free."""
    centre = (4.5, -7.0, 3.0)
    matrix = _matrix(np.array(centre), (4.5, 9.0, 1.5), 1000.0)

    def project(points):
        points = np.atleast_2d(points)
        seen = np.column_stack([points, np.ones(len(points))]) @ matrix.T
        return seen[:, :2] / seen[:, 2:]

    pixels = project([(x, y, 0.0) for x, y in CORNERS]).tolist()
    return project, fit_court(pixels, CORNERS, width=int(W), height=int(H)).court


TOSS = (0.0, 7.0, 19.0, 1.6)
FAR_SERVE = (1.1, 7.0, 18.6, 2.7)
NEAR_RECEPTION = (2.3, 4.0, 4.5, 0.8)
NEAR_SET = (3.6, 6.0, 8.2, 2.1)


def test_a_hidden_far_server_is_still_the_server() -> None:
    # Low behind the court a far toss looks like a ball anywhere; blockers stand before it.
    # DE: Tief hinter dem Feld sieht ein ferner Aufwurf aus wie ein Ball irgendwo.
    project, court = _behind_camera()
    times, pixels = _fly(
        [TOSS, FAR_SERVE, NEAR_RECEPTION, NEAR_SET, (4.4, 2.0, 8.0, 2.6)], project=project
    )
    others = _people((5, 4.0, 4.4, 0.8), (6, 6.0, 8.1, 2.1), (21, 6.5, 9.6, 2.2), project=project)

    def server_at(_t_s, _pixel, side, _hit_s):
        return Person(29, 7.0, 18.9, 0.9, 90.0, 1) if side else None

    touches, _ = rally_touches(
        times, pixels, court, width_px=W, height_px=H, people_at=others, server_at=server_at
    )
    assert [(t.kind, t.side) for t in touches][:2] == [("serve", 1), ("reception", 0)]
    assert touches[0].t_s == pytest.approx(1.1, abs=0.1)
    assert touches[0].person.track == 29
    assert touches[0].time_sure


def test_a_serve_cannot_arrive_at_once() -> None:
    # Half a second is too short for a serve: the first turn was the toss, the second the hit.
    # DE: Eine halbe Sekunde ist zu kurz: erst der Aufwurf, dann der Schlag.
    fast = np.array([0.0, 12.0, 1.0])
    contacts = [
        _contact(0.0, -1.5, 3.1, [], leaves=fast, served_cost=(0.0, 0.0)),
        _contact(0.5, 3.0, 2.6, [_person(18, 18.6, 0.1)], leaves=-fast, served_cost=(60.0, 0.0)),
        _contact(1.6, 3.0, 0.9, [_person(1, 3.0, 0.1)], leaves=fast),
    ]
    plays = read_rally(contacts).plays
    assert [(p.role, p.side) for p in plays] == [("serve", 1), ("touch", 0)]


def test_the_player_behind_the_line_is_the_server() -> None:
    frames = np.repeat(np.arange(30), 3)
    tracks = np.tile([7, 8, 9], 30)
    boxes = _boxes([(3.0, -1.0), (4.0, 1.5), (3.0, 19.0)])
    index = PeopleIndex(frames, tracks, np.tile(boxes, (30, 1)), None, COURT, fps=FPS)
    ball = _project([(3.0, -0.8, 2.5)])[0]
    server_at = index.server_on({7: 0, 8: 0, 9: 1})
    assert server_at(0.5, ball, 0, 0.5).track == 7
    assert server_at(0.5, ball, 1, 0.5) is None  # nobody near the ball there
    assert index.server_on({7: 1})(0.5, ball, 0, 0.5) is None  # the other team's


def _boxes(spots: list[tuple[float, float]]) -> np.ndarray:
    """Boxes of people 1.9 m tall standing there (DE: Boxen von 1,9 m großen Leuten dort)."""
    out = []
    for x_m, y_m in spots:
        feet, head = _project([(x_m, y_m, 0.0), (x_m, y_m, 1.9)])
        tall = feet[1] - head[1]
        out.append([feet[0] - 0.2 * tall, feet[1] - tall, feet[0] + 0.2 * tall, feet[1]])
    return np.array(out)


def test_hidden_feet_do_not_make_a_front_player_the_server() -> None:
    # Behind the line at the toss only because the feet were hidden, in the court at the hit.
    # DE: Beim Aufwurf nur wegen verdeckter Füße hinter der Linie, beim Schlag im Feld.
    frames = np.arange(45)
    boxes = _boxes([(3.0, 19.0)] * 15 + [(3.0, 13.0)] * 30)
    server_at = PeopleIndex(frames, np.full(45, 9), boxes, None, COURT, fps=FPS).server_on({9: 1})
    ball = _project([(3.0, 19.0, 2.3)])[0]
    assert server_at(5 / FPS, ball, 1, 5 / FPS).track == 9
    assert server_at(5 / FPS, ball, 1, 30 / FPS) is None


def test_a_jump_does_not_move_a_player_over_the_net() -> None:
    feet = _project([(4.0, 8.4, 0.0)])[0]
    frames = np.arange(60)
    boxes = np.array([[feet[0] - 40, feet[1] - 200, feet[0] + 40, feet[1]]] * 60)
    boxes[25:36, [1, 3]] -= 60  # in the air (DE: in der Luft)
    index = PeopleIndex(frames, np.full(60, 7), boxes, None, COURT, fps=FPS)
    person = index(30 / FPS, np.array([feet[0], feet[1] - 260]))[0]
    assert (person.track, person.side) == (7, 0)
    assert person.y_m == pytest.approx(8.4, abs=0.2)
    assert index.on_sides({7: 1})(30 / FPS, np.array([feet[0], feet[1] - 260]))[0].side == 1


def test_gap_is_measured_from_the_arms() -> None:
    kp = np.zeros((1, 17, 3))
    kp[0, 7], kp[0, 9] = (100, 100, 0.9), (100, 60, 0.9)  # elbow, wrist
    box = np.array([[60.0, 50.0, 140.0, 250.0]])
    assert ball_gap(np.array([100.0, 40.0]), box, kp)[0] == pytest.approx(0.0, abs=0.01)
    # Inside the box but far from the arms: not theirs (DE: in der Box, fern der Arme).
    assert ball_gap(np.array([140.0, 150.0]), box, kp)[0] > 0.3


@pytest.mark.parametrize("seed", [0, 1, 3])
def test_the_first_bounce_ends_the_rally_whatever_the_noise(seed: int) -> None:
    """The drawn match with missing and shaky sightings (DE: mit Lücken und Rauschen)."""
    rng = np.random.default_rng(seed)
    half = drawn_match.second_set()
    width, height = drawn_match.WIDTH, drawn_match.HEIGHT
    clicks = calibration_points(STAND)
    court = fit_court(
        list(clicks.values()), [COURT_POINTS[n][:2] for n in clicks], width=width, height=height
    ).court
    rows = []
    for track, path in enumerate(half.paths.values()):
        for frame, (x_m, y_m) in enumerate(path):
            u, v, px_per_m = STAND.project(x_m, y_m)
            rows.append((frame, track, u - 0.25 * px_per_m, v - 1.85 * px_per_m,
                         u + 0.25 * px_per_m, v))  # fmt: skip
    table = np.array(sorted(rows))
    people = PeopleIndex(
        table[:, 0].astype(int), table[:, 1].astype(int), table[:, 2:], None, court, fps=25
    )
    for rally in half.rallies:
        frames = np.arange(rally.serve_frame - 45, rally.landing_frame + 40)
        frames = frames[~np.isnan(half.ball[frames, 0]) & (rng.random(len(frames)) > 0.05)]
        pixels = np.array([STAND.project(*half.ball[f])[:2] for f in frames])
        pixels += rng.normal(0, 1.0, pixels.shape)
        _, ending = rally_touches(
            frames / 25, pixels, court, width_px=width, height_px=height, people_at=people
        )
        assert ending.t_s * 25 == pytest.approx(rally.landing_frame, abs=4)
        assert ending.winner_side == int(rally.winner != half.near)
