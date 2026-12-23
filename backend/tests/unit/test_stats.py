"""Tests for cv/stats.py (distance, zones, heatmap).

DE: Tests für cv/stats.py (Distanz, Zonen, Heatmap).
"""

from __future__ import annotations

import pytest

from volleytrack.cv.stats import heatmap, player_stats, zone


def _positions(xs: list[float], ys: list[float], *, fps: float = 25.0) -> list[dict]:
    return [
        {
            "frame_idx": i,
            "t_s": i / fps,
            "track_id": "t",
            "x_m": xs[i],
            "y_m": ys[i],
            "speed_mps": 0.0,
            "visible": True,
            "interpolated": False,
        }
        for i in range(len(xs))
    ]


def test_distance_within_two_percent() -> None:
    n = 10
    stats = player_stats(_positions([float(i) for i in range(n)], [0.0] * n), fps=25.0)
    assert stats["distance_m"] == pytest.approx(9.0, rel=0.02)


def test_zones_correct_for_scripted_points() -> None:
    # Side A (y < 9), facing the net.
    assert zone(0.5, 5.0) == 5  # left-back
    assert zone(0.5, 8.0) == 4  # left-front
    assert zone(4.5, 5.0) == 6  # middle-back
    assert zone(4.5, 8.0) == 3  # middle-front
    assert zone(8.5, 5.0) == 1  # right-back
    assert zone(8.5, 8.0) == 2  # right-front
    # Side B (y > 9) mirrors the x axis.
    assert zone(0.5, 10.0) == 2  # right-front
    assert zone(8.5, 10.0) == 4  # left-front
    assert zone(0.5, 13.0) == 1  # right-back
    assert zone(8.5, 13.0) == 5  # left-back


def test_heatmap_shape_and_normalisation() -> None:
    positions = _positions([4.5, 4.5, 4.5], [9.0, 9.0, 9.0])
    hm = heatmap(positions)
    assert hm.ndim == 2
    assert hm.max() == pytest.approx(1.0, abs=1e-6)
    assert hm.min() >= 0.0


def test_compute_stats_merges_tracks_of_one_player() -> None:
    # Regression: a second track of the same player overwrote the first one.
    # DE: Regression: ein zweiter Track desselben Spielers überschrieb den ersten.
    from volleytrack.cv.stats import compute_stats

    def walk(track_id: str, frames: range) -> list[dict]:
        return [
            {
                "frame_idx": f,
                "track_id": track_id,
                "x_m": 1.0 + 0.04 * f,
                "y_m": 3.0,
                "speed_mps": 1.0,
                "visible": True,
            }
            for f in frames
        ]

    positions = walk("4", range(0, 50)) + walk("9", range(100, 150)) + walk("5", range(0, 50))
    meta = {"4": {"team_id": "T", "number": 7}, "9": {"team_id": "T", "number": 7}}
    result = compute_stats(positions, fps=25.0, track_meta=meta)

    player = result["players"]["player:T:7"]
    assert player["visible_s"] == 4.0  # both tracks, 2 s each
    assert player["track_ids"] == ["4", "9"]
    assert player["track_id"] == "4"
    assert result["players"]["track:5"]["track_id"] == "5"


def test_compute_stats_groups_unassigned_tracks_by_slot() -> None:
    from volleytrack.cv.stats import compute_stats

    def pos(track_id: str, f: int) -> dict:
        return {
            "frame_idx": f,
            "t_s": f / 10.0,
            "track_id": track_id,
            "x_m": 1.0 + 0.1 * f,
            "y_m": 1.0,
            "speed_mps": 1.0,
            "visible": True,
            "interpolated": False,
        }

    positions = [pos("1", f) for f in range(10)] + [pos("2", f) for f in range(20, 30)]
    meta = {"1": {"team_id": "t", "identity": "A3"}, "2": {"team_id": "t", "identity": "A3"}}
    result = compute_stats(positions, fps=10.0, track_meta=meta)
    assert list(result["players"]) == ["slot:A3"]
    player = result["players"]["slot:A3"]
    assert player["label"] == "A3" and player["track_ids"] == ["1", "2"]


def test_estimated_positions_count_for_distance_but_not_top_speed() -> None:
    from volleytrack.cv.stats import player_stats

    base = [
        {"frame_idx": f, "x_m": 0.04 * f, "y_m": 0.0, "speed_mps": 1.0, "visible": True}
        for f in range(50)
    ]
    guessed = [
        {
            "frame_idx": f,
            "x_m": 2.0 + 0.3 * (f - 50),
            "y_m": 0.0,
            "speed_mps": 7.5,
            "visible": True,
            "estimated": True,
        }
        for f in range(50, 75)
    ]
    stats = player_stats(base + guessed, fps=25.0)
    assert stats["max_speed_mps"] < 1.5
    assert stats["sprints"] == 0
    assert stats["distance_m"] > 7.0  # the estimated stretch is still walked


def _walk(track_id: str, frames: range, *, speed: float = 1.0, y_m: float = 3.0) -> list[dict]:
    return [
        {
            "frame_idx": f,
            "track_id": track_id,
            "x_m": speed / 25.0 * f,
            "y_m": y_m,
            "speed_mps": speed,
            "visible": True,
        }
        for f in frames
    ]


def test_two_tracks_on_one_player_count_once() -> None:
    # Regression: overlapping tracks of one player doubled their time and distance.
    # DE: Regression: überlappende Tracks eines Spielers verdoppelten Zeit und Distanz.
    alone = player_stats(_walk("1", range(100)), fps=25.0)
    double = player_stats(_walk("1", range(100)) + _walk("2", range(30, 80), y_m=3.5), fps=25.0)
    assert double["visible_s"] == alone["visible_s"] == 4.0
    assert double["distance_m"] == pytest.approx(alone["distance_m"])


def test_changing_to_a_track_elsewhere_is_no_walk() -> None:
    stats = player_stats(_walk("1", range(50)) + _walk("2", range(50, 100), y_m=9.0), fps=25.0)
    assert stats["distance_m"] == pytest.approx(2 * 49 / 25.0)


def test_short_runs_with_a_gap_are_not_one_sprint() -> None:
    bursts = _walk("1", range(0, 8), speed=5.0) + _walk("1", range(100, 108), speed=5.0)
    assert player_stats(bursts, fps=25.0)["sprints"] == 0
    assert player_stats(_walk("1", range(0, 16), speed=5.0), fps=25.0)["sprints"] == 1


def test_combine_weights_zones_by_time() -> None:
    from volleytrack.services.stats import combine

    def part(visible_s: float, zone_1: float) -> dict:
        return {
            "key": "player:T:7",
            "label": "№7",
            "visible_s": visible_s,
            "distance_m": visible_s,
            "max_speed_mps": visible_s / 100,
            "sprints": 1,
            "zones_pct": {"1": zone_1, "2": 1 - zone_1},
        }

    total = combine([part(540.0, 1.0), part(60.0, 0.0)])
    assert total["zones_pct"] == pytest.approx({"1": 0.9, "2": 0.1})
    assert total["distance_per_min"] == pytest.approx(60.0)
    assert (total["max_speed_mps"], total["sprints"]) == (5.4, 2)
