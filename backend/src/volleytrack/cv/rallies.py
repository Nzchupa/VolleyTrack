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

from volleytrack.cv.rows import Rows


@dataclass
class Rally:
    frame_start: int
    frame_end: int
    serving_team: str | None = None


def activity_signal(
    positions: Rows | list[dict], *, fps: float, smooth_s: float = 1.0
) -> dict[int, float]:
    """Median speed of visible players on the court per frame, smoothed over ``smooth_s``.

    Only foot points on the court (± 1 m) count: people standing beside it (coach, subs)
    would pull the median towards zero and hide the rally.
    DE: Median-Geschwindigkeit der sichtbaren Spieler auf dem Feld (± 1 m); Personen
    daneben (Trainer, Auswechsler) würden den Median gegen null ziehen.
    """
    rows = Rows.of(positions)
    if not len(rows):
        return {}
    rows = rows.take(rows.column("visible").astype(bool) & on_court(rows))
    if not len(rows):
        return {}
    at, speeds = rows.column("frame_idx"), rows.column("speed_mps")
    order = np.lexsort((speeds, at))
    speeds = speeds[order]
    frames, first, count = np.unique(at[order], return_index=True, return_counts=True)
    medians = (speeds[first + (count - 1) // 2] + speeds[first + count // 2]) / 2.0
    # Averaged over real time and only over frames that have a value: a gap (nobody
    # visible, camera moved) or the start of the video does not pull the activity down.
    # DE: Über echte Zeit und nur über Frames mit Wert gemittelt: eine Lücke oder der
    # Videoanfang drückt die Aktivität nicht.
    index = frames - frames[0]
    dense = np.zeros(index[-1] + 1)
    present = np.zeros(index[-1] + 1)
    dense[index] = medians
    present[index] = 1.0
    kernel = np.ones(max(1, int(round(smooth_s * fps))))
    offset = (len(kernel) - 1) // 2
    total, count = (np.convolve(v, kernel)[offset : offset + len(v)] for v in (dense, present))
    return dict(zip(frames.tolist(), (total[index] / count[index]).tolist(), strict=True))


ACTIVITY_COURT_MARGIN_M = 1.0


def on_court(rows: Rows) -> np.ndarray:
    """Mask of foot points on the court, one metre around it included (DE: auf dem Feld)."""
    if "x_m" not in rows or "y_m" not in rows:
        return np.ones(len(rows), dtype=bool)  # older callers without coordinates
    x, y = rows.column("x_m"), rows.column("y_m")
    m = ACTIVITY_COURT_MARGIN_M
    return (x >= -m) & (x <= 9.0 + m) & (y >= -m) & (y <= 18.0 + m)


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
    """Hysteresis-based rally detection over the activity signal.

    Frames without a value (nobody visible, camera moved) say nothing: a long gap ends the
    rally before it and a start has to be seen without one.
    DE: Hysterese über dem Aktivitätssignal. Frames ohne Wert sagen nichts: eine lange
    Lücke beendet den Ballwechsel davor, ein Beginn muss lückenlos gesehen werden.
    """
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
    prev = frames[0]

    for frame in frames:
        gap = frame - prev - 1
        if in_rally and gap >= end_frames:
            spans.append((rally_start, max(rally_start, prev - end_count)))
            in_rally = False
            end_count = 0
        if gap > start_frames // 2:
            start_count = 0
        prev = frame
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
                    spans.append((rally_start, max(rally_start, frame - end_count + 1)))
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


def base_track_no(track_id: str) -> int | None:
    """Raw track number behind a positions ``track_id`` ("12", "12a" → 12; "m1" → None).

    DE: Roh-Tracknummer hinter einer ``track_id`` ("12", "12a" → 12; "m1" → None).
    """
    digits = track_id.rstrip("ab")
    return int(digits) if digits.isdigit() else None


def serving_teams(
    rallies: list[tuple[int, int]],
    positions: Rows | list[dict],
    track_teams: dict[str, str],
    *,
    fps: float,
    window_s: float = 1.0,
    court_length_m: float = 18.0,
) -> list[str | None]:
    """Team of the player standing behind an end line at each rally start (SPEC §5.8).

    Looks at positions within ``window_s`` around ``frame_start``; the behind-the-line
    track nearest in time to the start wins. ``track_teams`` maps positions
    ``track_id`` → team id; unknown tracks give no answer for that rally.
    DE: Team des Spielers hinter der Grundlinie zu Beginn jedes Ballwechsels (SPEC §5.8).
    """
    window = max(1, int(round(window_s * fps)))
    behind: dict[int, list[str]] = defaultdict(list)
    rows = Rows.of(positions)
    if len(rows):
        y_m = rows.column("y_m")
        for position in rows.take((y_m < 0.0) | (y_m > court_length_m)):
            behind[int(position["frame_idx"])].append(str(position["track_id"]))

    result: list[str | None] = []
    for frame_start, _frame_end in rallies:
        team: str | None = None
        # Nearest frames first: 0, -1, +1, -2, +2, …
        # DE: Nächste Frames zuerst.
        for offset in sorted(range(-window, window + 1), key=abs):
            teams = {
                track_teams[t] for t in behind.get(frame_start + offset, []) if t in track_teams
            }
            if len(teams) == 1:
                team = teams.pop()
                break
        result.append(team)
    return result
