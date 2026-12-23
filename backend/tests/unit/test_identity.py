"""Tests for cv/identity.py: stitching tracklets into stable player slots (synthetic).

DE: Tests für cv/identity.py: Tracklets zu stabilen Spieler-Slots verbinden (synthetisch).
"""

from __future__ import annotations

import numpy as np

from volleytrack.cv.identity import (
    Tracklet,
    make_tracklets,
    stitch_identities,
)

FPS = 10.0


def _player_path(seed: int, t: np.ndarray, side: float) -> np.ndarray:
    """Smooth wandering path inside one half of the court (x 0–9 m, y 0–9 or 9–18 m)."""
    rng = np.random.default_rng(seed)
    base = np.array([rng.uniform(1.5, 7.5), rng.uniform(1.5, 7.5) + side])
    phase = rng.uniform(0, 2 * np.pi, size=2)
    return base + 1.2 * np.stack([np.sin(0.4 * t + phase[0]), np.cos(0.3 * t + phase[1])], axis=1)


def _fragments(
    path: np.ndarray, t: np.ndarray, cuts: list[tuple[float, float]]
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Split a path into visible pieces, dropping the (start, end) gaps in ``cuts``."""
    visible = np.ones(len(t), dtype=bool)
    for start, end in cuts:
        visible &= ~((t >= start) & (t < end))
    pieces = []
    idx = np.flatnonzero(visible)
    for run in np.split(idx, np.flatnonzero(np.diff(idx) > 1) + 1):
        if len(run):
            pieces.append((t[run], path[run]))
    return pieces


def _scenario(rng_seed: int = 0):
    t = np.arange(0, 60, 1 / FPS)
    rng = np.random.default_rng(rng_seed)
    tracklets: list[Tracklet] = []
    truth: dict[int, str] = {}
    track_no = 0
    for team, side in (("team-a", 0.0), ("team-b", 9.0)):
        for player in range(6):
            path = _player_path(100 * rng_seed + 10 * player + (side > 0), t, side)
            # Several short losses (0.3–3 s) per player, at random times.
            # DE: Mehrere kurze Verluste (0,3–3 s) je Spieler zu zufälligen Zeiten.
            starts = np.sort(rng.uniform(2, 55, size=5))
            cuts = [(s, s + rng.uniform(0.3, 3.0)) for s in starts]
            for times, xy in _fragments(path, t, cuts):
                track_no += 1
                truth[track_no] = f"{team}:{player}"
                [tracklet] = make_tracklets(
                    {track_no: [{"t_s": float(v)} for v in times]},
                    {track_no: (xy[:, 0], xy[:, 1])},
                    {track_no: team},
                )
                tracklets.append(tracklet)
    return tracklets, truth


def _purity(result: dict[int, str], truth: dict[int, str]) -> float:
    """Share of tracklets whose slot's majority true player is their own player."""
    by_slot: dict[str, list[str]] = {}
    for track_no, slot in result.items():
        by_slot.setdefault(slot, []).append(truth[track_no])
    correct = sum(max(members.count(p) for p in set(members)) for members in by_slot.values())
    return correct / len(result)


def test_short_losses_are_stitched_into_six_slots_per_team() -> None:
    for seed in range(3):
        tracklets, truth = _scenario(seed)
        # No libero in this scenario, so capacity is exactly 6 per team.
        # DE: Kein Libero im Szenario, daher Kapazität genau 6 je Team.
        result = stitch_identities(
            tracklets,
            group_labels={"team-a": "A", "team-b": "B"},
            capacity={"team-a": 6, "team-b": 6},
        )

        assert set(result) == {t.track_no for t in tracklets}
        slots_a = {v for v in result.values() if v.startswith("A")}
        slots_b = {v for v in result.values() if v.startswith("B")}
        assert len(slots_a) == 6 and len(slots_b) == 6
        assert _purity(result, truth) >= 0.95


def test_teams_are_never_mixed() -> None:
    tracklets, truth = _scenario(1)
    result = stitch_identities(tracklets, group_labels={"team-a": "A", "team-b": "B"})
    for tracklet in tracklets:
        assert result[tracklet.track_no][0] == ("A" if tracklet.group == "team-a" else "B")


def test_impossible_jump_is_not_linked_but_capacity_merges_long_absence() -> None:
    # Player leaves at 10 s and re-enters at 40 s far away; with capacity 1 the
    # long-absence step still puts both pieces into one slot (substitute / return).
    # DE: Lange Abwesenheit: die Kapazität legt beide Stücke in einen Slot.
    a = Tracklet(1, "t", 0.0, 10.0, (1.0, 1.0), (1.0, 1.0))
    b = Tracklet(2, "t", 40.0, 50.0, (8.0, 8.0), (8.0, 8.0))
    assert stitch_identities([a, b], group_labels={"t": "A"}) == {1: "A1", 2: "A2"}
    assert stitch_identities([a, b], group_labels={"t": "A"}, capacity={"t": 1}) == {
        1: "A1",
        2: "A1",
    }


def test_overlapping_tracklets_never_share_a_slot() -> None:
    a = Tracklet(1, "t", 0.0, 10.0, (1.0, 1.0), (1.0, 1.0), court_s=10.0)
    b = Tracklet(2, "t", 5.0, 15.0, (1.0, 1.0), (1.0, 1.0), court_s=2.0)
    result = stitch_identities([a, b], group_labels={"t": "A"}, capacity={"t": 1})
    # Over capacity: the one with more time on the court keeps the slot, the other
    # (bench, coach) gets none instead of sharing it.
    assert result == {1: "A1"}


def test_overflow_slots_rank_by_time_on_court() -> None:
    rows = [{"t_s": i / 10.0} for i in range(50)]
    on_court = (np.full(50, 4.5), np.full(50, 4.0))
    beside = (np.full(50, 11.0), np.full(50, 4.0))
    tracklets = make_tracklets({1: rows, 2: rows}, {1: beside, 2: on_court}, {1: "t", 2: "t"})
    result = stitch_identities(tracklets, group_labels={"t": "A"}, capacity={"t": 1})
    assert result == {2: "A1"}


def test_unknown_team_gets_question_prefix() -> None:
    a = Tracklet(1, "", 0.0, 1.0, (1.0, 1.0), (1.0, 1.0))
    assert stitch_identities([a], group_labels={}) == {1: "?1"}


def test_make_tracklets_uses_median_of_ends() -> None:
    rows = [{"t_s": i / 10.0} for i in range(10)]
    xs = np.array([0.0, 0.0, 9.0, 0.0, 0.0, 5.0, 5.0, 5.0, 5.0, 5.0])
    ys = np.zeros(10)
    [tracklet] = make_tracklets({3: rows}, {3: (xs, ys)}, {3: None})
    assert tracklet.start_xy == (0.0, 0.0)  # outlier 9.0 ignored
    assert tracklet.end_xy == (5.0, 0.0)
    assert tracklet.group == ""
    assert (tracklet.t_start, tracklet.t_end) == (0.0, 0.9)


def test_clicked_players_never_share_a_slot() -> None:
    # Two tracklets that would merge by capacity (no overlap, small jump) stay apart when
    # each was clicked as a different player on the same anchor frame.
    # DE: Zwei Tracklets, die über die Kapazität verschmelzen würden, bleiben getrennt,
    # wenn sie auf demselben Anker-Frame als verschiedene Spieler angeklickt wurden.
    a = Tracklet(1, "t", 0.0, 10.0, (3.0, 3.0), (3.0, 3.0))
    b = Tracklet(2, "t", 30.0, 40.0, (3.5, 3.0), (3.5, 3.0))
    merged = stitch_identities([a, b], group_labels={"t": "A"}, capacity={"t": 1})
    assert merged[1] == merged[2]
    pinned = stitch_identities(
        [
            Tracklet(1, "t", 0.0, 10.0, (3.0, 3.0), (3.0, 3.0)),
            Tracklet(2, "t", 30.0, 40.0, (3.5, 3.0), (3.5, 3.0)),
        ],
        group_labels={"t": "A"},
        capacity={"t": 1},
        pins={1: "0:x", 2: "0:y"},
    )
    # Capacity 1 keeps one slot; both clicked, so the overflow one is dropped, never merged.
    # DE: Kapazität 1 behält einen Slot; der überzählige fällt weg, wird nie verschmolzen.
    assert len(set(pinned.values())) == 1 and len(pinned) == 1


def test_slots_do_not_run_into_a_dead_end() -> None:
    # Regression: two slots, never more than two people at once. Joining the closest pair
    # first (1 and 3) left 2 and 4 with nowhere to go, and a real player lost their slot.
    # DE: Regression: zwei Slots, nie mehr als zwei Personen gleichzeitig. Das nächste Paar
    # (1 und 3) zuerst zu verbinden nahm einem echten Spieler den Slot.
    def tracklet(no: int, start: float, end: float, x: float) -> Tracklet:
        return Tracklet(no, "t", start, end, (x, 3.0), (x, 3.0), court_s=end - start)

    tracklets = [
        tracklet(1, 0, 20, 1.0),
        tracklet(2, 0, 50, 8.0),
        tracklet(3, 70, 100, 1.0),
        tracklet(4, 35, 85, 5.0),
    ]
    slots = stitch_identities(tracklets, group_labels={"t": "A"}, capacity={"t": 2})
    assert slots == {1: "A1", 4: "A1", 2: "A2", 3: "A2"}


def test_a_visitor_gets_no_slot_when_all_are_taken() -> None:
    def tracklet(no: int, start: float, end: float, court_s: float) -> Tracklet:
        return Tracklet(no, "t", start, end, (no, 3.0), (no, 3.0), court_s=court_s)

    tracklets = [tracklet(1, 0, 60, 60), tracklet(2, 0, 60, 60), tracklet(3, 10, 30, 2)]
    slots = stitch_identities(tracklets, group_labels={"t": "A"}, capacity={"t": 2})
    assert slots == {1: "A1", 2: "A2"}
