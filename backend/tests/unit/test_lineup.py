"""Tests for cv/lineup.py (slots → zones 1–6).

DE: Tests für cv/lineup.py.
"""

from __future__ import annotations

from volleytrack.cv.lineup import match_slots_to_zones, zone_centres


def test_near_side_rotation_with_server_behind_end_line() -> None:
    # Serving team on the near half; zone 1 serves from behind the end line (y < 0),
    # front row stands close to the net, everyone off-centre.
    # DE: Aufschlagteam auf der nahen Hälfte, Zone 1 hinter der Grundlinie.
    slots = {
        "A1": (8.0, -1.0),  # server → zone 1
        "A2": (7.0, 8.0),  # 2
        "A3": (4.0, 8.2),  # 3
        "A4": (2.0, 8.0),  # 4
        "A5": (2.5, 4.0),  # 5
        "A6": (5.0, 3.5),  # 6
    }
    assert match_slots_to_zones(slots) == {"A1": 1, "A2": 2, "A3": 3, "A4": 4, "A5": 5, "A6": 6}


def test_far_side_is_mirrored() -> None:
    near = {f"B{z}": xy for z, xy in zone_centres(True).items()}
    far = {slot: (9.0 - x, 18.0 - y) for slot, (x, y) in near.items()}
    assert match_slots_to_zones(far) == {f"B{z}": z for z in range(1, 7)}


def test_extra_slot_stays_unmatched() -> None:
    slots = {f"A{z}": xy for z, xy in zone_centres(True).items()}
    slots["A7"] = (4.5, 30.0)  # far off court
    result = match_slots_to_zones(slots)
    assert "A7" not in result and len(result) == 6
    assert match_slots_to_zones({}) == {}
