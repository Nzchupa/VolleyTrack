"""Ball trajectory and rally hints on synthetic candidates.

DE: Ball-Flugbahn und Ballwechsel-Hinweise mit synthetischen Kandidaten.
"""

from __future__ import annotations

import json

import numpy as np

from volleytrack.cv.ball import (
    BALL_NET,
    BALL_PRESETS,
    BallTrackParams,
    FakeBallDetector,
    ball_batch_size,
    build_ball_track,
    find_bounces,
    is_ball_net,
    rally_hint,
    read_ball_track,
    read_candidates,
    refine_rally_bounds,
    team_sides,
    track_params,
    write_ball_track,
)
from volleytrack.cv.detect import detect_video

FPS = 30.0
WIDTH = 1920.0


def _box(frame: int, x: float, y: float, conf: float = 0.6, size: float = 10.0) -> dict:
    half = size / 2
    return {
        "frame_idx": frame,
        "t_s": frame / FPS,
        "x1": x - half,
        "y1": y - half,
        "x2": x + half,
        "y2": y + half,
        "conf": conf,
    }


def _flight(frame: int) -> tuple[float, float]:
    """Ball flies left → right, falls (accelerating) to y=800 at frame 60, bounces up."""
    x = 200.0 + 20.0 * frame
    if frame <= 60:
        y = 200.0 + 0.375 * (frame - 20) ** 2
    else:
        y = 800.0 - 18.0 * (frame - 60) + 0.375 * (frame - 60) ** 2
    return x, y


def _scene(rng: np.random.Generator, n_frames: int = 90) -> list[dict]:
    rows = []
    for frame in range(n_frames):
        # 15 % of frames the detector misses the ball.
        # DE: In 15 % der Frames verfehlt der Detektor den Ball.
        if rng.random() > 0.15 or frame in (59, 60, 61):
            rows.append(_box(frame, *_flight(frame)))
        # A lamp that the detector sees as a ball in every frame, with high confidence.
        # DE: Eine Lampe, die der Detektor in jedem Frame mit hoher Konfidenz als Ball sieht.
        rows.append(_box(frame, 1500.0, 100.0, conf=0.9))
        # Random noise far from the ball.
        # DE: Zufälliges Rauschen weit weg vom Ball.
        if rng.random() < 0.3:
            rows.append(_box(frame, rng.uniform(0, 1900), rng.uniform(900, 1000), conf=0.3))
        # A huge box (a head) is never a ball.
        # DE: Eine riesige Box (ein Kopf) ist nie ein Ball.
        rows.append(_box(frame, 900.0, 500.0, conf=0.95, size=200.0))
    return rows


def test_track_follows_ball_and_ignores_lamp_and_noise() -> None:
    rows = _scene(np.random.default_rng(1))
    track = build_ball_track(rows, fps=FPS, width_px=WIDTH)
    frames = {r["frame_idx"]: r for r in track}
    assert len(frames) >= 85
    for frame, row in frames.items():
        x, y = _flight(frame)
        assert abs(row["x_px"] - x) < 15, frame
        assert abs(row["y_px"] - y) < 15, frame
    assert any(r["interpolated"] for r in track)
    assert all(abs(r["x_px"] - 1500) > 50 or abs(r["y_px"] - 100) > 50 for r in track)


def test_short_gap_between_tracklets_is_bridged_but_long_one_is_not() -> None:
    rows = [_box(f, *_flight(f)) for f in range(0, 20)]
    rows += [_box(f, *_flight(f)) for f in range(25, 45)]  # 5 missing frames → bridged
    rows += [_box(f, *_flight(f)) for f in range(80, 90)]  # 35 missing → not bridged
    track = build_ball_track(rows, fps=FPS, width_px=WIDTH)
    frames = {r["frame_idx"] for r in track}
    assert set(range(0, 45)) <= frames
    assert not frames & set(range(50, 75))


def test_empty_and_static_only_give_no_track() -> None:
    assert build_ball_track([], fps=FPS, width_px=WIDTH) == []
    lamp = [_box(f, 500.0, 500.0) for f in range(300)]
    assert build_ball_track(lamp, fps=FPS, width_px=WIDTH) == []


def test_find_bounce_returns_lowest_point() -> None:
    points = [{"frame_idx": f, "x_px": _flight(f)[0], "y_px": _flight(f)[1]} for f in range(40, 80)]
    bounces = find_bounces(points, FPS)
    assert [b["frame_idx"] for b in bounces] == [60]
    # Ball still falling at the end: no bounce.
    # DE: Ball fällt am Ende noch: kein Aufprall.
    assert find_bounces(points[:15], FPS) == []


def _top_down_homography(px_per_m: float = 50.0) -> np.ndarray:
    # Synthetic top-down camera: image pixels = metres × 50.
    # DE: Synthetische Draufsicht: Bildpixel = Meter × 50.
    return np.diag([1 / px_per_m, 1 / px_per_m, 1.0])


def _ball_rows(points: list[tuple[int, float, float]]) -> list[dict]:
    return [
        {"frame_idx": f, "t_s": f / FPS, "x_px": x, "y_px": y, "conf": 0.5, "interpolated": False}
        for f, x, y in points
    ]


def test_rally_hint_winner_for_ball_in_and_out() -> None:
    sides = {"team-a": 0, "team-b": 1}
    # Lands at y = 800 px = 16 m (side 1, in) → team on side 0 wins.
    # DE: Landet bei y = 16 m (Seite 1, im Feld) → Team auf Seite 0 gewinnt.
    ball = _ball_rows([(f, 225.0, _flight(f)[1]) for f in range(0, 75)])
    hint = rally_hint(10, 70, ball, fps=FPS, homography=_top_down_homography(), sides=sides)
    assert hint is not None
    assert hint["confidence"] == "high" and hint["end_frame"] == 60
    assert hint["landing"] == "in" and hint["landing_side"] == 1
    assert hint["winner_team_id"] == "team-a"
    assert hint["start_frame"] == 0

    # Same flight shifted to land at y = 20 m (out behind side 1) → team on side 1 wins.
    # DE: Landet bei y = 20 m (Aus hinter Seite 1) → Team auf Seite 1 gewinnt.
    out = _ball_rows([(f, 225.0, _flight(f)[1] + 200.0) for f in range(0, 75)])
    hint = rally_hint(10, 70, out, fps=FPS, homography=_top_down_homography(), sides=sides)
    assert hint is not None and hint["landing"] == "out"
    assert hint["winner_team_id"] == "team-b"


def test_attack_in_the_air_is_not_the_landing() -> None:
    # A high camera: the set falls towards the attacker, the attack flies up in the picture
    # to the far side. The touch projects behind the court (20 m), the landing is at 16 m.
    # DE: Hohe Kamera: der Angriff fliegt im Bild nach oben. Der Kontakt liegt projiziert
    # hinter dem Feld (20 m), der Aufprall bei 16 m.
    heights = [1000 - 12 * abs(f - 50) for f in range(20, 58)]  # touch at frame 50, y = 1000
    heights += [904 - 26 * k for k in range(1, 7)] + [748 + 13 * k for k in range(1, 5)]
    heights += [800 - 9 * k for k in range(1, 12)]  # landing at frame 67, y = 800
    ball = _ball_rows([(20 + k, 225.0, float(y)) for k, y in enumerate(heights)])
    assert [b["frame_idx"] for b in find_bounces(ball, FPS)] == [50, 67]
    hint = rally_hint(
        20, 75, ball, fps=FPS, homography=_top_down_homography(), sides={"a": 0, "b": 1}
    )
    assert hint is not None
    assert (hint["end_frame"], hint["landing"], hint["winner_team_id"]) == (67, "in", "a")


def test_rally_hint_without_bounce_or_ball() -> None:
    falling = _ball_rows([(f, 225.0, _flight(f)[1]) for f in range(0, 50)])
    hint = rally_hint(0, 50, falling, fps=FPS, homography=_top_down_homography())
    assert hint is not None and hint["confidence"] == "low"
    assert hint["winner_team_id"] is None and hint["landing_side"] is None
    # Ball in fewer than 30 % of the rally frames says nothing.
    # DE: Ball in weniger als 30 % der Frames sagt nichts.
    sparse = _ball_rows([(f, 225.0, 300.0) for f in range(0, 20)])
    assert rally_hint(0, 300, sparse, fps=FPS, homography=None) is None


def test_refine_rally_bounds() -> None:
    hint = {"start_frame": 40, "end_frame": 300, "confidence": "high"}
    assert refine_rally_bounds(60, 320, hint, fps=FPS) == (40, 315)
    # Too far away: keep the activity bounds.
    # DE: Zu weit weg: Aktivitätsgrenzen behalten.
    assert refine_rally_bounds(200, 600, hint, fps=FPS) == (200, 600)
    assert refine_rally_bounds(60, 320, None, fps=FPS) == (60, 320)


def test_team_sides_from_positions() -> None:
    positions = [
        {"frame_idx": 5, "track_id": "1", "y_m": 3.0, "visible": True},
        {"frame_idx": 5, "track_id": "2", "y_m": 14.0, "visible": True},
        {"frame_idx": 500, "track_id": "1", "y_m": 14.0, "visible": True},  # outside range
    ]
    sides = team_sides(positions, {"1": "a", "2": "b"}, 0, 100)
    assert sides == {"a": 0, "b": 1}


def test_ball_pass_with_fake_detector_end_to_end(sample_video, tmp_path) -> None:
    detector = FakeBallDetector(lambda f: _flight(f % 90) if f % 7 else None)
    out_dir = tmp_path / "ball_detections"
    summary = detect_video(sample_video, out_dir, detector, preset="ball", model="fake")
    assert summary.frames_done > 0
    candidates = read_candidates(out_dir)
    track = build_ball_track(candidates, fps=FPS, width_px=WIDTH)
    assert track
    path = tmp_path / "ball_track.parquet"
    write_ball_track(track, path)
    assert read_ball_track(path)[0]["frame_idx"] == track[0]["frame_idx"]


def test_ball_outside_the_court_volume_is_ignored() -> None:
    # A second "ball" rolls along the floor beside the court (cart, bench). With the
    # court volume as ROI only the ball in play is left.
    # DE: Ein zweiter „Ball“ rollt neben dem Feld; mit dem Feldvolumen bleibt nur der Spielball.
    rows = []
    for frame in range(60):
        rows.append(_box(frame, *_flight(frame)))
        rows.append(_box(frame, 1700.0 + 2.0 * frame, 1000.0, conf=0.9))
    roi = np.array([[100, 0], [1650, 0], [1650, 1080], [100, 1080]], dtype=np.float32)
    track = build_ball_track(rows, fps=FPS, width_px=WIDTH, roi=roi)
    assert track and all(r["x_px"] < 1650 for r in track)


def test_blurred_ball_is_kept() -> None:
    # Fast spike: motion blur makes the box three times longer than wide.
    # DE: Schneller Angriff: Unschärfe macht die Box dreimal so lang wie breit.
    rows = []
    for frame in range(20):
        x, y = _flight(frame)
        rows.append({**_box(frame, x, y), "x1": x - 15, "x2": x + 15})
    assert len(build_ball_track(rows, fps=FPS, width_px=WIDTH)) == 20


def test_ball_held_by_someone_off_the_court_is_ignored() -> None:
    # A spare ball moved around in the hands of a person on the bench.
    # DE: Ein Ersatzball in den Händen einer Person auf der Bank.
    rows = [_box(f, 1700.0 + 3.0 * f, 900.0 - 2.0 * f, conf=0.9) for f in range(40)]
    assert build_ball_track(rows, fps=FPS, width_px=WIDTH)  # without people info: a "ball"
    person = np.array([[1650.0, 750.0, 1900.0, 1080.0]], dtype=np.float32)
    blockers = {f: person for f in range(40)}
    assert build_ball_track(rows, fps=FPS, width_px=WIDTH, blockers=blockers) == []


def test_close_ball_at_the_serve_toss_is_kept() -> None:
    rows = [_box(f, *_flight(f), size=80.0) for f in range(20)]
    assert len(build_ball_track(rows, fps=FPS, width_px=WIDTH)) == 20


def test_tracklets_are_not_bridged_against_their_flight() -> None:
    # The ball flies right and up, is lost, and 6 frames later a false spot appears far
    # below (a shoe): close enough by distance, but not where the flight was going.
    # DE: Ball fliegt nach rechts oben, geht verloren; 6 Frames später ein Fehlpunkt weit
    # unten (ein Schuh): nah genug nach Abstand, aber nicht in Flugrichtung.
    rows = [_box(f, 500.0 + 15.0 * f, 600.0 - 10.0 * f) for f in range(20)]
    rows += [_box(f, 800.0 + 1.5 * (f - 25), 700.0 + 1.0 * (f - 25)) for f in range(25, 40)]
    track = build_ball_track(rows, fps=FPS, width_px=WIDTH)
    frames = {r["frame_idx"] for r in track}
    assert not any(20 <= f < 25 for f in frames)  # no line drawn across the gap


def test_flight_gap_is_bridged_along_the_parabola() -> None:
    # 15 missing frames (0.5 s, longer than the linear bridge): the fill follows the
    # falling curve, not a straight line.
    # DE: 15 fehlende Frames (0,5 s): die Füllung folgt der Fallkurve, keiner Geraden.
    rows = [_box(f, *_flight(f)) for f in range(0, 21)]
    rows += [_box(f, *_flight(f)) for f in range(36, 52)]
    track = {r["frame_idx"]: r for r in build_ball_track(rows, fps=FPS, width_px=WIDTH)}
    assert set(range(21, 36)) <= set(track)
    for f in range(21, 36):
        x, y = _flight(f)
        assert abs(track[f]["x_px"] - x) < 3 and abs(track[f]["y_px"] - y) < 3
        assert track[f]["interpolated"]


def test_no_parabola_across_a_hit() -> None:
    # The bounce at frame 60 lies in the 0.5 s gap: one parabola cannot fit both sides.
    # DE: Der Aufprall bei Frame 60 liegt in der Lücke: keine Parabel passt beidseits.
    rows = [_box(f, *_flight(f)) for f in range(38, 53)]
    rows += [_box(f, *_flight(f)) for f in range(68, 85)]
    frames = {r["frame_idx"] for r in build_ball_track(rows, fps=FPS, width_px=WIDTH)}
    assert not frames & set(range(53, 68))


def test_landing_is_where_the_ball_touches_the_floor() -> None:
    # A camera 3 m high, 6 m behind the end line, looking down the court. The ball lies on
    # the floor; the tracker reports its centre.
    # DE: Kamera 3 m hoch, 6 m hinter der Grundlinie. Der Ball liegt auf dem Boden; der
    # Tracker meldet seinen Mittelpunkt.
    from volleytrack.cv.ball import BALL_RADIUS_M, _floor_contact

    f, pitch = 1000.0, np.deg2rad(15.0)
    view = np.array(
        [[1, 0, 0], [0, -np.sin(pitch), -np.cos(pitch)], [0, np.cos(pitch), -np.sin(pitch)]]
    )
    camera = np.array([[f, 0, 960.0], [0, f, 540.0], [0, 0, 1.0]]) @ view
    centre = np.array([4.5, -6.0, 3.0])
    homography = np.linalg.inv(np.column_stack([camera[:, 0], camera[:, 1], -camera @ centre]))
    for x, y in ((2.0, 0.1), (8.0, 12.0)):
        p = camera @ (np.array([x, y, BALL_RADIUS_M]) - centre)
        ball = p[:2] / p[2]
        found = _floor_contact(homography, *ball)
        assert np.hypot(found[0] - x, found[1] - y) < 0.12
        raw = np.append(ball, 1.0) @ homography.T
        assert abs(raw[1] / raw[2] - y) > 0.2  # what was reported before


def test_known_landing_is_not_searched_again() -> None:
    # A dig at frame 40 and the floor at 60: from the end moved to the landing, the dig
    # would come first.
    # DE: Abwehr bei Frame 40, Boden bei 60: vom verschobenen Ende aus käme die Abwehr zuerst.
    ball = [
        {
            "frame_idx": f,
            "x_px": 300.0,
            "y_px": 200.0 - 6 * abs(f - 40 if f < 50 else f - 60),
            "interpolated": False,
        }
        for f in range(20, 75)
    ]
    hint = rally_hint(20, 72, ball, fps=FPS, homography=None, landing_frame=60)
    assert (hint["end_frame"], hint["confidence"]) == (60, "high")


def test_rallies_do_not_overlap() -> None:
    from volleytrack.cv.ball import separate_rallies

    assert separate_rallies([(300, 500), (0, 310)]) == [(0, 310), (311, 500)]


def test_short_flight_before_a_long_one_is_kept() -> None:
    # The old flight still has false candidates after the hit, while the new one has begun.
    # DE: Der alte Flug hat nach dem Schlag noch Fehlkandidaten, der neue hat schon begonnen.
    rows = [_box(k, 900.0 - 5.0 * k, 450.0 + 5.0 * k, conf=0.6) for k in range(19)]
    rows += [
        _box(k, 850.0 - 6.0 * (k - 15), 700.0 - 9.0 * (k - 15), conf=0.8) for k in range(15, 90)
    ]
    # Somebody's head, less sure than the ball (DE: ein Kopf, unsicherer als der Ball).
    rows += [_box(k, 1180.0 - 5.0 * k, 520.0 + k, conf=0.3) for k in range(16)]
    track = {r["frame_idx"]: r for r in build_ball_track(rows, fps=FPS, width_px=WIDTH)}
    assert abs(track[8]["x_px"] - 860.0) < 5


def test_smoothing_does_not_round_off_a_hit() -> None:
    rows = [_box(k, 400.0 + 25.0 * min(k, 80 - k), 500.0) for k in range(60)]
    track = {r["frame_idx"]: r for r in build_ball_track(rows, fps=FPS, width_px=WIDTH)}
    assert abs(track[40]["x_px"] - 1400.0) < 1


def test_model_name_decides_the_network() -> None:
    assert is_ball_net(BALL_PRESETS["balanced"].model)
    assert is_ball_net("data/models/ball.npz")
    assert not is_ball_net("data/models/ball.pt")
    assert ball_batch_size("data/models/ball.pt") == 8
    assert ball_batch_size(BALL_PRESETS["eco"].model) % 9 == 0


def test_flights_the_network_is_never_sure_of_are_dropped() -> None:
    ball = [_box(k, *_flight(k), conf=0.9 if k % 5 == 0 else 0.3) for k in range(40)]
    hand = [_box(k, 300.0 + 8.0 * k, 900.0, conf=0.45) for k in range(60, 90)]
    params = BallTrackParams(min_sure_conf=0.6)
    kept = {r["frame_idx"] for r in build_ball_track(ball + hand, fps=FPS, width_px=WIDTH)}
    sure = build_ball_track(ball + hand, fps=FPS, width_px=WIDTH, params=params)
    assert kept >= set(range(60, 90))
    assert {r["frame_idx"] for r in sure} == set(range(40))


def test_track_params_follow_the_model_of_the_pass(tmp_path) -> None:
    def limit(model: str) -> float:
        (tmp_path / "checkpoint.json").write_text(json.dumps({"model": model}))
        return track_params(tmp_path).min_sure_conf

    assert track_params(tmp_path).min_sure_conf == 0  # nothing known about the pass
    assert limit(BALL_NET) == limit(f"{BALL_NET}|all") == limit("ballnet-1") > 0
    assert limit("data/models/ball.npz") > 0
    assert limit("yolo11x.pt") == 0
