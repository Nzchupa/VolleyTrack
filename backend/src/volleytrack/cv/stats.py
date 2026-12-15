"""Player and event statistics (SPEC §5.9).

Per-player stats (visible time, distance, speeds, sprints, zones) plus the heatmap
array, serve formation and rally stats. "Valid" means visible and speed ≤ cap.
DE: Spieler- und Event-Statistiken (SPEC §5.9).
"""

from __future__ import annotations

import math
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from volleytrack.cv.geometry import EXTENDED_COURT, NET_Y_M
from volleytrack.cv.postprocess import SPEED_CAP_MPS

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


def _valid(positions: list[dict]) -> list[dict]:
    return [p for p in positions if p["visible"] and p["speed_mps"] <= SPEED_CAP_MPS]


def _count_sprints(valid: list[dict], fps: float) -> int:
    min_frames = max(1, int(round(SPRINT_MIN_S * fps)))
    count = 0
    run = 0
    for position in valid:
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


def player_stats(positions: list[dict], *, fps: float) -> dict:
    """Statistics for a single player (one track's positions)."""
    valid = sorted(_valid(positions), key=lambda p: int(p["frame_idx"]))

    visible_s = len(valid) / fps if fps > 0 else 0.0
    distance_m = 0.0
    for a, b in zip(valid, valid[1:], strict=False):
        if int(b["frame_idx"]) - int(a["frame_idx"]) == 1:
            distance_m += math.hypot(b["x_m"] - a["x_m"], b["y_m"] - a["y_m"])

    avg_speed_mps = distance_m / visible_s if visible_s > 0 else 0.0
    distance_per_min = distance_m / (visible_s / 60.0) if visible_s > 0 else 0.0

    speeds = np.array([p["speed_mps"] for p in valid], dtype=np.float64)
    window = max(1, int(round(MAX_SPEED_WINDOW_S * fps)))
    if len(speeds) == 0:
        max_speed_mps = 0.0
    elif len(speeds) >= window:
        rolling = np.convolve(speeds, np.ones(window) / window, mode="valid")
        max_speed_mps = float(rolling.max())
    else:
        max_speed_mps = float(speeds.max())

    return {
        "visible_s": visible_s,
        "distance_m": distance_m,
        "distance_per_min": distance_per_min,
        "avg_speed_mps": avg_speed_mps,
        "max_speed_mps": max_speed_mps,
        "sprints": _count_sprints(valid, fps),
        "zones_pct": zone_pct(valid),
    }


def heatmap(
    positions: list[dict], *, cell_m: float = HEATMAP_CELL_M, sigma_m: float = HEATMAP_SIGMA_M
) -> np.ndarray:
    """2D heatmap over the extended court (0.25 m cells, Gaussian blur σ = 0.5 m, normalised)."""
    x_min, x_max, y_min, y_max = EXTENDED_COURT
    nx = int(round((x_max - x_min) / cell_m))
    ny = int(round((y_max - y_min) / cell_m))
    histogram = np.zeros((ny, nx), dtype=np.float32)
    for position in positions:
        if not position["visible"]:
            continue
        xi = int((position["x_m"] - x_min) / cell_m)
        yi = int((position["y_m"] - y_min) / cell_m)
        if 0 <= xi < nx and 0 <= yi < ny:
            histogram[yi, xi] += 1.0
    blurred = cv2.GaussianBlur(histogram, (0, 0), sigmaX=sigma_m / cell_m)
    peak = blurred.max()
    if peak > 0:
        blurred /= peak
    return blurred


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


def serve_formation(positions: list[dict], rallies: list, *, fps: float) -> list[dict]:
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


def compute_stats(positions: list[dict], *, fps: float, track_meta: dict | None = None) -> dict:
    """Aggregate stats, keyed by player (team + number) where assigned, else by track.

    ``track_meta`` maps a track id to ``{"team_id", "number"}``. Assigned tracks use a
    stable player key so the same player can be summed across videos; unassigned tracks
    keep a per-video track key.
    DE: Statistiken nach Spieler (Team + Nummer) gruppiert, sonst nach Track.
    """
    meta = track_meta or {}
    by_track: dict[str, list[dict]] = defaultdict(list)
    for position in positions:
        by_track[position["track_id"]].append(position)

    players: dict[str, dict] = {}
    for track_id, track_positions in by_track.items():
        stats = player_stats(track_positions, fps=fps)
        assignment = meta.get(track_id) or {}
        team_id = assignment.get("team_id")
        number = assignment.get("number")
        if team_id is not None and number is not None:
            key = f"player:{team_id}:{number}"
            players[key] = {
                **stats,
                "key": key,
                "team_id": team_id,
                "number": number,
                "label": f"№{number}",
            }
        else:
            key = f"track:{track_id}"
            players[key] = {
                **stats,
                "key": key,
                "team_id": None,
                "number": None,
                "track_id": track_id,
                "label": f"#{track_id}",
            }

    return {"fps": fps, "players": players}
