"""Rally detection from the per-frame activity signal (SPEC §5.8).

Activity is the median speed of on-court players per frame, smoothed over 1 s. Rallies
start when activity exceeds ``start_threshold`` for ``start_duration`` and end when it
drops below ``end_threshold`` for ``end_duration``; gaps shorter than ``merge_gap`` are
merged and rallies shorter than ``min_rally`` are dropped.
DE: Rally-Erkennung aus dem Aktivitätssignal pro Frame (SPEC §5.8).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

import numpy as np


@dataclass
class Rally:
    frame_start: int
    frame_end: int
    serving_team: str | None = None


def activity_signal(
    positions: list[dict], *, fps: float, smooth_s: float = 1.0
) -> dict[int, float]:
    """Median speed of visible players per frame, smoothed over ``smooth_s``."""
    by_frame: dict[int, list[float]] = defaultdict(list)
    for position in positions:
        if position["visible"]:
            by_frame[int(position["frame_idx"])].append(float(position["speed_mps"]))

    frames = sorted(by_frame)
    signal = np.array([float(np.median(by_frame[f])) for f in frames])
    window = max(1, int(round(smooth_s * fps)))
    if len(signal) > 1 and window > 1:
        kernel = np.ones(window) / window
        signal = np.convolve(signal, kernel, mode="same")
    return dict(zip(frames, signal, strict=True))


def detect_rallies(
    activity: dict[int, float],
    *,
    fps: float,
    start_threshold: float = 1.2,
    end_threshold: float = 0.6,
    start_duration_s: float = 1.0,
    end_duration_s: float = 2.0,
    min_rally_s: float = 3.0,
    merge_gap_s: float = 1.5,
) -> list[Rally]:
    """Hysteresis-based rally detection over the activity signal."""
    frames = sorted(activity)
    if not frames:
        return []

    start_frames = max(1, int(round(start_duration_s * fps)))
    end_frames = max(1, int(round(end_duration_s * fps)))

    spans: list[tuple[int, int]] = []
    in_rally = False
    start_count = 0
    end_count = 0
    rally_start = 0

    for frame in frames:
        value = activity[frame]
        if not in_rally:
            if value > start_threshold:
                start_count += 1
                if start_count >= start_frames:
                    in_rally = True
                    rally_start = frame - start_count + 1
            else:
                start_count = 0
        else:
            if value < end_threshold:
                end_count += 1
                if end_count >= end_frames:
                    spans.append((rally_start, frame - end_count + 1))
                    in_rally = False
                    start_count = 0
                    end_count = 0
            else:
                end_count = 0
    if in_rally:
        spans.append((rally_start, frames[-1]))

    # Merge gaps shorter than merge_gap_s.
    merge_frames = max(1, int(round(merge_gap_s * fps)))
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start - merged[-1][1] <= merge_frames:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))

    min_frames = max(1, int(round(min_rally_s * fps)))
    return [
        Rally(frame_start=start, frame_end=end)
        for start, end in merged
        if end - start + 1 >= min_frames
    ]
