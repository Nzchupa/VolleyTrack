"""Lens distortion with one number (division model).

A wide lens such as a GoPro bends straight court lines, more so towards the picture edges.
The division model describes that with a single strength and can be inverted exactly:
``straight = centre + (seen − centre) / (1 + strength · r²)``, with r the distance from the
picture centre in half diagonals. Negative = barrel (lines bow outwards), 0 = no distortion.
DE: Linsenverzeichnung mit einer Zahl (Divisionsmodell). Weitwinkel wie GoPro krümmen gerade
Linien, zum Bildrand hin stärker. Negativ = tonnenförmig, 0 = keine Verzeichnung.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Lens:
    strength: float
    width: float
    height: float

    @property
    def centre(self) -> np.ndarray:
        return np.array([self.width / 2.0, self.height / 2.0])

    @property
    def radius_px(self) -> float:
        return float(np.hypot(self.width, self.height)) / 2.0

    def undistort(self, points_px) -> np.ndarray:
        """Seen pixels (N, 2) → where a lens without distortion would show them."""
        offset = (np.asarray(points_px, dtype=np.float64) - self.centre) / self.radius_px
        r2 = (offset**2).sum(axis=1, keepdims=True)
        # The limit is only reached far outside the picture.
        # DE: Die Grenze wird nur weit außerhalb des Bildes erreicht.
        return self.centre + self.radius_px * offset / np.maximum(1.0 + self.strength * r2, 0.05)

    def distort(self, points_px) -> np.ndarray:
        """The inverse of ``undistort`` (DE: die Umkehrung von ``undistort``)."""
        offset = (np.asarray(points_px, dtype=np.float64) - self.centre) / self.radius_px
        r2 = (offset**2).sum(axis=1, keepdims=True)
        root = np.sqrt(np.maximum(1.0 - 4.0 * self.strength * r2, 0.0))
        return self.centre + self.radius_px * offset * 2.0 / (1.0 + root)
