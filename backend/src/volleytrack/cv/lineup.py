"""Match stitched player slots to court zones 1–6 for a starting lineup (SPEC §5.6b).

Court coordinates: x 0–9 m across, y 0–18 m along, net at y = 9, attack lines at y = 6 and 12.
A team on the near half (y < 9) faces +y, so its right is +x; the far half is mirrored.
Zones: 2-3-4 front row right→left, 1-6-5 back row right→left (zone 1 = server).
Slots are matched to zones as a whole (Hungarian on distance to zone centres): at a serve
players overlap legally and stand off-centre, but their relative order is fixed by the rules.
DE: Spieler-Slots den Zonen 1–6 einer Startaufstellung zuordnen (Ungarische Methode auf die
Abstände zu den Zonenmitten); die relative Ordnung ist durch die Regeln festgelegt.
"""

from __future__ import annotations

import numpy as np
from scipy.optimize import linear_sum_assignment

NET_Y_M = 9.0

# Zone centres for the near half (facing +y).
# DE: Zonenmitten für die nahe Hälfte (Blick nach +y).
_NEAR_ZONES: dict[int, tuple[float, float]] = {
    1: (7.5, 3.0),
    6: (4.5, 3.0),
    5: (1.5, 3.0),
    2: (7.5, 7.5),
    3: (4.5, 7.5),
    4: (1.5, 7.5),
}


def zone_centres(near_side: bool) -> dict[int, tuple[float, float]]:
    """Centres of zones 1–6 for a team on the near (y < 9) or far half."""
    if near_side:
        return dict(_NEAR_ZONES)
    return {zone: (9.0 - x, 18.0 - y) for zone, (x, y) in _NEAR_ZONES.items()}


def match_slots_to_zones(slot_xy: dict[str, tuple[float, float]]) -> dict[str, int]:
    """Return ``slot → zone`` for up to six slots of one team at a rally start.

    The team's half is taken from the median y of its slots. With more than six slots
    (libero, a stray box) the six closest to the zones win; extra slots stay unmatched.
    DE: ``Slot → Zone`` für bis zu sechs Slots eines Teams zu Ballwechselbeginn; die
    Hälfte folgt aus dem Median-y; bei mehr als sechs gewinnen die sechs nächsten.
    """
    if not slot_xy:
        return {}
    slots = sorted(slot_xy)
    near = float(np.median([slot_xy[s][1] for s in slots])) < NET_Y_M
    centres = zone_centres(near)
    zones = sorted(centres)
    cost = np.array(
        [
            [np.hypot(slot_xy[s][0] - centres[z][0], slot_xy[s][1] - centres[z][1]) for z in zones]
            for s in slots
        ]
    )
    rows, cols = linear_sum_assignment(cost)
    return {slots[r]: zones[c] for r, c in zip(rows, cols, strict=True)}
