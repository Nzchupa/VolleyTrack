"""Which frames of a video a detection pass looks at.

DE: Welche Frames eines Videos ein Erkennungslauf ansieht.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class FrameSchedule:
    """Every ``stride``-th frame; outside ``play`` only every ``idle_stride``-th one.

    ``play`` holds ``(first, last)`` frame ranges, sorted and without overlap; ``None`` means
    the whole video counts as play. ``idle_stride`` None skips pauses completely; otherwise it
    is a multiple of ``stride``, so all frames lie on the grid the tracker steps through.
    DE: Jeder ``stride``-te Frame, außerhalb von ``play`` nur jeder ``idle_stride``-te.
    ``play`` None: das ganze Video zählt als Spiel. ``idle_stride`` None: Pausen entfallen.
    """

    stride: int = 1
    play: tuple[tuple[int, int], ...] | None = None
    idle_stride: int | None = None

    def __post_init__(self) -> None:
        if self.idle_stride is not None and self.idle_stride % self.stride:
            raise ValueError("idle_stride must be a multiple of stride")

    def in_play(self, frame_idx: int) -> bool:
        if self.play is None:
            return True
        k = bisect_right(self.play, (frame_idx, float("inf"))) - 1
        return k >= 0 and frame_idx <= self.play[k][1]

    def wants(self, frame_idx: int) -> bool:
        if frame_idx % self.stride:
            return False
        if self.in_play(frame_idx):
            return True
        return self.idle_stride is not None and frame_idx % self.idle_stride == 0

    def count(self, total_frames: int) -> int:
        """Number of wanted frames among the first ``total_frames``."""
        if self.play is None:
            return -(-total_frames // self.stride)
        wanted = np.zeros(max(0, total_frames), dtype=bool)
        if self.idle_stride is not None:
            wanted[:: self.idle_stride] = True
        for first, last in self.play:
            wanted[-(-first // self.stride) * self.stride : last + 1 : self.stride] = True
        return int(wanted.sum())


def idle_stride_for(fps: float, stride: int, samples_per_s: float) -> int:
    """Largest multiple of ``stride`` that still gives about ``samples_per_s``."""
    return max(1, round(fps / samples_per_s / stride)) * stride
