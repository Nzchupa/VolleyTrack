"""Player and event statistics (SPEC §5.9).

Per-player stats (visible time, distance, speeds, sprints, zones) plus the heatmap
array, serve formation and rally stats. "Valid" means visible and speed ≤ cap.
DE: Spieler- und Event-Statistiken (SPEC §5.9).
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

import cv2
import numpy as np

from volleytrack.cv.geometry import EXTENDED_COURT, NET_Y_M
from volleytrack.cv.postprocess import SPEED_CAP_MPS
from volleytrack.cv.reuse import Kept, key_of
from volleytrack.cv.rows import Rows

SPRINT_SPEED_MPS = 4.0
SPRINT_MIN_S = 0.5
MAX_SPEED_WINDOW_S = 0.5
HEATMAP_CELL_M = 0.25
HEATMAP_SIGMA_M = 0.5


def zone(x_m: float, y_m: float) -> int:
    """Volleyball zone 1–6 in the player's own half, facing the net.

    Front row = within 3 m of the net; columns are 3 m wide. Right/left are as seen by the
    team facing the net, so the x axis is mirrored for the far side. Points behind the end
    line fall into the nearest back-row zone.
    DE: Zone 1–6 in der eigenen Hälfte, mit Blick zum Netz.
    """
    side_a = y_m < NET_Y_M
    x_from_net_view = x_m if side_a else 9.0 - x_m
    front = abs(y_m - NET_Y_M) <= 3.0
    if x_from_net_view > 6.0:
        return 2 if front else 1  # right
    if x_from_net_view < 3.0:
        return 4 if front else 5  # left
    return 3 if front else 6  # middle


def _valid(positions: Rows | list[dict]) -> list[dict]:
    return [p for p in positions if p["visible"] and p["speed_mps"] <= SPEED_CAP_MPS]


def _one_per_frame(positions: list[dict]) -> list[dict]:
    """One sample per frame, in frame order: a player is in one place at a time.

    Several tracks of one player can overlap (two boxes on one person, a track kept alive
    next to the new one); counting both doubled time and distance. Seen samples win over
    filled ones, then the track of the previous frame goes on.
    DE: Ein Sample je Frame: ein Spieler ist nur an einem Ort. Überlappende Tracks eines
    Spielers zählten Zeit und Distanz doppelt. Gesehene Samples vor aufgefüllten, dann
    bleibt der Track des vorigen Frames.
    """
    by_frame: dict[int, list[dict]] = defaultdict(list)
    for position in positions:
        by_frame[int(position["frame_idx"])].append(position)
    out: list[dict] = []
    for frame in sorted(by_frame):
        last = out[-1].get("track_id") if out else None
        out.append(
            min(
                by_frame[frame],
                key=lambda p: (
                    bool(p.get("estimated")),
                    bool(p.get("interpolated")),
                    p.get("track_id") != last,
                ),
            )
        )
    return out


def _segments(samples: list[dict]) -> list[list[dict]]:
    """Runs of samples in consecutive frames (DE: Läufe aufeinanderfolgender Frames)."""
    out: list[list[dict]] = []
    for sample in samples:
        if out and int(sample["frame_idx"]) - int(out[-1][-1]["frame_idx"]) == 1:
            out[-1].append(sample)
        else:
            out.append([sample])
    return out


def _steps(segment: list[dict]) -> Iterator[tuple[dict, dict]]:
    """Pairs of samples whose distances add up to the walk of an unbroken stretch.

    One frame apart while moving. While standing on the spot only the first and the last
    sample count: the jitter between them is not a walk.
    DE: Sample-Paare, deren Abstände den Weg ergeben: in Bewegung Frame für Frame, im Stand
    nur das erste und das letzte Sample, denn das Zittern dazwischen ist kein Weg.
    """
    start = segment[0]
    for a, b in zip(segment, segment[1:], strict=False):
        if a.get("still") and b.get("still") and a.get("track_id") == b.get("track_id"):
            continue
        if start is not a:
            yield start, a
        yield a, b
        start = b
    if start is not segment[-1]:
        yield start, segment[-1]


def _count_sprints(segment: list[dict], fps: float) -> int:
    min_frames = max(1, int(round(SPRINT_MIN_S * fps)))
    count = 0
    run = 0
    for position in segment:
        if position["speed_mps"] > SPRINT_SPEED_MPS:
            run += 1
        else:
            if run >= min_frames:
                count += 1
            run = 0
    if run >= min_frames:
        count += 1
    return count


def zone_pct(valid: list[dict]) -> dict[int, float]:
    counts = [0] * 6
    for position in valid:
        z = zone(float(position["x_m"]), float(position["y_m"]))
        if 1 <= z <= 6:
            counts[z - 1] += 1
    total = sum(counts)
    if total == 0:
        return {z: 0.0 for z in range(1, 7)}
    return {z: counts[z - 1] / total for z in range(1, 7)}


def player_stats(positions: Rows | list[dict], *, fps: float) -> dict:
    """Statistics for a single player (the positions of all their tracks)."""
    valid = _one_per_frame(_valid(positions))

    visible_s = len(valid) / fps if fps > 0 else 0.0
    distance_m = 0.0
    for segment in _segments(valid):
        for a, b in _steps(segment):
            step_m = math.hypot(b["x_m"] - a["x_m"], b["y_m"] - a["y_m"])
            # Changing over to another track of the player is not a walk.
            # DE: Der Wechsel auf einen anderen Track des Spielers ist kein Weg.
            if a.get("track_id") == b.get("track_id") or step_m * fps <= SPEED_CAP_MPS:
                distance_m += step_m

    avg_speed_mps = distance_m / visible_s if visible_s > 0 else 0.0
    distance_per_min = distance_m / (visible_s / 60.0) if visible_s > 0 else 0.0

    # Estimated stretches (player hidden, path guessed) count for distance and time, but
    # never for top speed or sprints: a guess must not set a record. Both are measured
    # within unbroken stretches, so two short runs with a gap between are not one sprint.
    # DE: Geschätzte Abschnitte zählen für Distanz und Zeit, nie für Höchsttempo/Sprints.
    # Beides nur innerhalb lückenloser Abschnitte.
    observed = _segments([p for p in valid if not p.get("estimated")])
    window = max(1, int(round(MAX_SPEED_WINDOW_S * fps)))
    speeds = [np.array([p["speed_mps"] for p in segment], dtype=np.float64) for segment in observed]
    rolling = [
        float(np.convolve(v, np.ones(window) / window, mode="valid").max())
        for v in speeds
        if len(v) >= window
    ]
    # Nothing as long as the window: the best average there is.
    # DE: Kein Abschnitt so lang wie das Fenster: bester vorhandener Mittelwert.
    max_speed_mps = max(rolling or [float(v.mean()) for v in speeds], default=0.0)

    estimated_s = sum(bool(p.get("estimated")) for p in valid) / fps if fps > 0 else 0.0
    return {
        "visible_s": visible_s,
        # Of that: bridged while the player was hidden (reliability mark, SPEC §5.9).
        # DE: Davon überbrückt, während der Spieler verdeckt war (Verlässlichkeit).
        "estimated_s": estimated_s,
        "distance_m": distance_m,
        "distance_per_min": distance_per_min,
        "avg_speed_mps": avg_speed_mps,
        "max_speed_mps": max_speed_mps,
        "sprints": sum(_count_sprints(segment, fps) for segment in observed),
        "zones_pct": zone_pct(valid),
    }


def occupancy(positions: Rows | list[dict], *, cell_m: float = HEATMAP_CELL_M) -> np.ndarray:
    """Visible samples per cell of the extended court.

    DE: Sichtbare Samples je Zelle des erweiterten Spielfelds.
    """
    x_min, x_max, y_min, y_max = EXTENDED_COURT
    nx = int(round((x_max - x_min) / cell_m))
    ny = int(round((y_max - y_min) / cell_m))
    histogram = np.zeros((ny, nx), dtype=np.float32)
    for position in _one_per_frame([p for p in positions if p["visible"]]):
        xi = math.floor((position["x_m"] - x_min) / cell_m)
        yi = math.floor((position["y_m"] - y_min) / cell_m)
        if 0 <= xi < nx and 0 <= yi < ny:
            histogram[yi, xi] += 1.0
    return histogram


def smooth_heatmap(
    histogram: np.ndarray, *, cell_m: float = HEATMAP_CELL_M, sigma_m: float = HEATMAP_SIGMA_M
) -> np.ndarray:
    """Blur (σ in metres) and scale to a peak of 1 (DE: weichzeichnen, Maximum auf 1)."""
    blurred = cv2.GaussianBlur(histogram, (0, 0), sigmaX=sigma_m / cell_m)
    peak = blurred.max()
    if peak > 0:
        blurred /= peak
    return blurred


def heatmap(
    positions: Rows | list[dict],
    *,
    cell_m: float = HEATMAP_CELL_M,
    sigma_m: float = HEATMAP_SIGMA_M,
) -> np.ndarray:
    """2D heatmap over the extended court (0.25 m cells, Gaussian blur σ = 0.5 m, normalised)."""
    return smooth_heatmap(occupancy(positions, cell_m=cell_m), cell_m=cell_m, sigma_m=sigma_m)


def render_heatmap(heatmap_array: np.ndarray, path: Path, *, title: str = "Heatmap") -> None:
    """Render a heatmap array to a PNG file."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    x_min, x_max, y_min, y_max = EXTENDED_COURT
    fig, ax = plt.subplots(figsize=(4.5, 8))
    ax.imshow(
        heatmap_array,
        origin="lower",
        cmap="YlOrRd",
        extent=(x_min, x_max, y_min, y_max),
        aspect="equal",
    )
    ax.set_xlabel("x (m)")
    ax.set_ylabel("y (m)")
    ax.set_title(title)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120)
    plt.close(fig)


def serve_formation(positions: Rows | list[dict], rallies: list, *, fps: float) -> list[dict]:
    """Positions of all players at each rally start (SPEC §5.9)."""
    by_frame: dict[int, list[dict]] = defaultdict(list)
    for position in positions:
        by_frame[int(position["frame_idx"])].append(position)

    formations = []
    for rally in rallies:
        players = by_frame.get(int(rally.frame_start), [])
        formations.append(
            {
                "rally_start_frame": int(rally.frame_start),
                "players": [
                    {"track_id": p["track_id"], "x_m": p["x_m"], "y_m": p["y_m"]} for p in players
                ],
            }
        )
    return formations


def _player_stats(positions: Rows, fps: float, kept: Kept | None) -> dict:
    """``player_stats``, or its result from an earlier run (DE: … aus einem früheren Lauf)."""
    if kept is None:
        return player_stats(positions, fps=fps)
    key = key_of("stats", fps, positions.names, *map(positions.column, positions.names))
    if key not in kept:
        # Through JSON either way, so a first and a repeated run read the same (keys are text).
        # DE: Immer über JSON, damit erster und wiederholter Lauf gleich aussehen.
        kept[key] = json.loads(json.dumps(player_stats(positions, fps=fps)))
    return kept[key]


def compute_stats(
    positions: Rows | list[dict],
    *,
    fps: float,
    track_meta: dict | None = None,
    kept: Kept | None = None,
) -> dict:
    """Aggregate stats, keyed by player (team + number) where assigned, else by track.

    ``track_meta`` maps a track id to ``{"team_id", "number"}`` or, for tracks only
    stitched into a slot, ``{"team_id", "identity"}``. Assigned tracks use a
    stable player key so the same player can be summed across videos; unassigned tracks
    keep a per-video track key. ``kept``: players whose positions are as in an earlier run
    keep their numbers from there.
    DE: Statistiken nach Spieler (Team + Nummer) gruppiert, sonst nach Track.
    """
    meta = track_meta or {}
    # Group by player key first: several tracks of one player (track lost and found
    # again) are one player, not the last track overwriting the others.
    # DE: Erst nach Spieler gruppieren: mehrere Tracks eines Spielers sind ein Spieler.
    rows = Rows.of(positions)
    by_key: dict[str, list[Rows]] = defaultdict(list)
    track_ids_by_key: dict[str, list[str]] = defaultdict(list)
    info: dict[str, dict] = {}
    for track_id, track_rows in (rows.groups("track_id") if len(rows) else {}).items():
        assignment = meta.get(track_id) or {}
        team_id = assignment.get("team_id")
        number = assignment.get("number")
        identity = assignment.get("identity")
        if team_id is not None and number is not None:
            key = f"player:{team_id}:{number}"
            info.setdefault(key, {"team_id": team_id, "number": number, "label": f"№{number}"})
        elif identity:
            # A stitched slot (e.g. "A3") without a number yet: one player per video.
            # DE: Ein verbundener Slot (z. B. "A3") ohne Nummer: ein Spieler pro Video.
            key = f"slot:{identity}"
            info.setdefault(
                key, {"team_id": team_id, "number": None, "label": identity, "identity": identity}
            )
        else:
            key = f"track:{track_id}"
            info.setdefault(key, {"team_id": None, "number": None, "label": f"#{track_id}"})
        by_key[key].append(track_rows)
        track_ids_by_key[key].append(track_id)

    players: dict[str, dict] = {}
    for key, parts in by_key.items():
        key_positions = Rows.concat(parts, rows.names)
        track_ids = track_ids_by_key[key]
        players[key] = {
            **_player_stats(key_positions, fps, kept),
            **info[key],
            "key": key,
            # First track id lets the UI fetch a heatmap; all ids are listed too.
            # DE: Erste Track-ID für die Heatmap; alle IDs zusätzlich.
            "track_id": track_ids[0],
            "track_ids": track_ids,
        }

    return {"fps": fps, "players": players}
