"""The court is found from painted lines among those of other games (cv/court_lines.py).

DE: Das Feld wird an gemalten Linien zwischen denen anderer Sportarten gefunden.
"""

from __future__ import annotations

import math
from functools import lru_cache

import cv2
import numpy as np
import pytest

from volleytrack.cv.court_lines import _provable_points, find_court, still_picture
from volleytrack.cv.geometry import COURT_LINES, COURT_POINTS

WIDTH, HEIGHT = 1280, 720
FLOOR = (120, 165, 190)  # BGR
YELLOW = (40, 210, 240)
GREEN = (70, 130, 40)


class Hall:
    """A pinhole camera behind the near end line (DE: Lochkamera hinter der Grundlinie)."""

    def __init__(self, x_m: float = 3.0, pan_deg: float = 6.0) -> None:
        tilt, pan = math.radians(20), math.radians(pan_deg)
        forward = np.array(
            [math.sin(pan) * math.cos(tilt), math.cos(pan) * math.cos(tilt), -math.sin(tilt)]
        )
        right = np.array([math.cos(pan), -math.sin(pan), 0.0])
        self._turn = np.stack([right, np.cross(forward, right), forward])
        self._place = np.array([x_m, -9.0, 5.5])

    def pixel(self, x_m: float, y_m: float, z_m: float = 0.0) -> tuple[float, float]:
        x, y, depth = self._turn @ (np.array([x_m, y_m, z_m]) - self._place)
        return WIDTH / 2 + 900 * x / depth, HEIGHT / 2 + 900 * y / depth

    def line(self, picture: np.ndarray, a: tuple, b: tuple, colour: tuple, px: int = 3) -> None:
        ends = [tuple(round(v * 16) for v in self.pixel(*p)) for p in (a, b)]
        cv2.line(picture, *ends, colour, px, cv2.LINE_AA, shift=4)

    def draw(self, *, court: bool = True) -> np.ndarray:
        picture = np.full((HEIGHT, WIDTH, 3), (150, 150, 150), np.uint8)
        floor = [self.pixel(*p) for p in ((-9, -4), (18, -4), (18, 28), (-9, 28))]
        cv2.fillConvexPoly(picture, np.array(floor, np.int32), FLOOR)
        # Lines of another game around and across the court (DE: Linien einer anderen Sportart).
        for a, b in [((-3, -3), (-3, 25)), ((12, -3), (12, 25)), ((-3, 11), (12, 11)),
                     ((-3, 4), (12, 4)), ((2, -3), (2, 25)), ((7.2, -3), (7.2, 25))]:  # fmt: skip
            self.line(picture, a, b, GREEN)
        if court:
            for a, b in COURT_LINES:
                self.line(picture, a, b, YELLOW)
            for z in (2.43, 1.43):
                self.line(picture, (-0.3, 9, z), (9.3, 9, z), (250, 250, 250), 4)
            for x in (0, 9):
                self.line(picture, (x, 9, 1.43), (x, 9, 2.43), (250, 250, 250), 3)
        noise = np.random.default_rng(3).normal(0, 1.5, picture.shape)
        return np.clip(picture + noise, 0, 255).astype(np.uint8)


@lru_cache(maxsize=1)
def _found():
    return find_court(Hall().draw())


def test_finds_the_volleyball_court_among_other_lines() -> None:
    hall, found = Hall(), _found()
    assert found is not None
    assert len(found.points) >= 6
    for name, seen in found.points.items():
        # Near is y = 0 and left is left, as the owner would click them.
        # DE: Nah ist y = 0 und links ist links, wie der Besitzer klicken würde.
        assert math.dist(seen, hall.pixel(*COURT_POINTS[name])) < 3.0, name


def test_other_lines_alone_are_no_court() -> None:
    assert find_court(Hall().draw(court=False)) is None


def test_empty_picture_is_no_court() -> None:
    assert find_court(np.full((HEIGHT, WIDTH, 3), 128, np.uint8)) is None


def test_placed_corners_stay_and_the_rest_follows() -> None:
    hall = Hall()
    hints = {name: hall.pixel(*COURT_POINTS[name]) for name in ("corner_bl", "corner_br")}
    found = find_court(hall.draw(), hints)
    assert found is not None
    assert found.points["corner_bl"] == pytest.approx(hints["corner_bl"])
    assert math.dist(found.points["attack_tr"], hall.pixel(9, 12)) < 3.0


def test_still_picture_has_no_moving_people(tmp_path) -> None:
    path = tmp_path / "clip.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 25, (320, 240))
    for i in range(100):
        frame = np.full((240, 320, 3), 90, np.uint8)
        cv2.rectangle(frame, (i * 3, 80), (i * 3 + 25, 160), (255, 255, 255), -1)
        writer.write(frame)
    writer.release()
    picture = still_picture(path, frame_idx=0, fps=25)
    assert picture is not None
    assert np.abs(picture.astype(int) - 90).max() < 12
    assert still_picture(tmp_path / "missing.mp4", frame_idx=0, fps=25) is None


def test_points_without_paint_do_not_vouch_for_the_accuracy() -> None:
    points = {name: (float(i), 0.0) for i, name in enumerate(COURT_POINTS)}
    near = {name: points[name] for name in ("corner_bl", "corner_br")}

    few = _provable_points(points, set(points) - set(near), near)
    assert few is not None
    assert set(few) == {"corner_bl", "corner_br", "corner_tl", "corner_tr"}

    enough = _provable_points(points, {"corner_tl", "corner_tr"}, {})
    assert enough is not None
    assert set(enough) == set(points) - {"corner_tl", "corner_tr"}
