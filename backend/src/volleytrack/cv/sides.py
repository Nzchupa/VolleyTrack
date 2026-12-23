"""Side switches inside one video (SPEC §5.6d).

Teams change halves between sets, often within one recording. The owner marks the frames;
everything that reads a team off the side of the net then works in the "team frame": court
coordinates turned by 180° while the teams are on swapped sides, as if they never moved.
DE: Seitenwechsel innerhalb eines Videos. Der Besitzer markiert die Frames; alles, was das
Team an der Netzseite erkennt, rechnet im „Team-Rahmen“: Feldkoordinaten um 180° gedreht,
solange die Teams getauscht stehen, als hätten sie nie gewechselt.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np

from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M


def swapped(frames: np.ndarray, switches: Sequence[int]) -> np.ndarray:
    """Whether the teams are on swapped halves at each frame (a switch counts from its frame).

    DE: Ob die Teams je Frame getauscht stehen (ein Wechsel gilt ab seinem Frame).
    """
    return np.searchsorted(np.sort(np.asarray(switches, dtype=np.int64)), frames, "right") % 2 == 1


def swapped_at(frame: int, switches: Sequence[int]) -> bool:
    return bool(swapped(np.array([frame]), switches)[0])


def turn(
    x_m: np.ndarray, y_m: np.ndarray, where: np.ndarray | bool
) -> tuple[np.ndarray, np.ndarray]:
    """Court positions turned by 180° around the centre of the court where ``where`` is true.

    DE: Feldpositionen um 180° um die Feldmitte gedreht, wo ``where`` gilt.
    """
    return np.where(where, COURT_WIDTH_M - x_m, x_m), np.where(where, COURT_LENGTH_M - y_m, y_m)


def other_side(side: str) -> str:
    return "far" if side == "near" else "near"
