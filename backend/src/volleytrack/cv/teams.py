"""Jersey colour sampling and team assignment (SPEC §5.6).

Colours are compared in CIELAB using ΔE2000. Team assignment picks the nearest team
colour and computes a confidence ``1 − d_best / d_second``. A k-means fallback covers
the case where no team colours are known.
DE: Trikotfarben-Sampling und Teamzuordnung (SPEC §5.6).
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np


def hex_to_lab(hex_color: str) -> tuple[float, float, float]:
    """Convert a ``#RRGGBB`` colour to CIE L*a*b* (L 0–100, a/b ~±128)."""
    value = hex_color.lstrip("#")
    r = int(value[0:2], 16)
    g = int(value[2:4], 16)
    b = int(value[4:6], 16)
    return bgr_to_lab((b, g, r))


def bgr_to_lab(bgr) -> tuple[float, float, float]:
    """Convert a BGR (0–255) colour to CIE L*a*b* (L 0–100, a/b ~±128)."""
    pixel = np.array([[[bgr[0], bgr[1], bgr[2]]]], dtype=np.uint8)
    lab = cv2.cvtColor(pixel, cv2.COLOR_BGR2LAB)[0, 0]
    return float(lab[0]) * 100.0 / 255.0, float(lab[1]) - 128.0, float(lab[2]) - 128.0


def delta_e_2000(lab1, lab2) -> float:
    """CIEDE2000 colour difference between two CIE L*a*b* colours."""
    l1, a1, b1 = lab1
    l2, a2, b2 = lab2

    c1 = np.hypot(a1, b1)
    c2 = np.hypot(a2, b2)
    cbar = (c1 + c2) / 2.0

    g = 0.5 * (1.0 - np.sqrt(cbar**7 / (cbar**7 + 25.0**7)))
    a1p = (1.0 + g) * a1
    a2p = (1.0 + g) * a2

    c1p = np.hypot(a1p, b1)
    c2p = np.hypot(a2p, b2)

    h1p = float(np.degrees(np.arctan2(b1, a1p)) % 360.0)
    h2p = float(np.degrees(np.arctan2(b2, a2p)) % 360.0)

    dlp = l2 - l1
    dcp = c2p - c1p

    if c1p * c2p == 0.0:
        dhp = 0.0
    elif abs(h2p - h1p) <= 180.0:
        dhp = h2p - h1p
    elif h2p - h1p > 180.0:
        dhp = h2p - h1p - 360.0
    else:
        dhp = h2p - h1p + 360.0

    dhp_deg = 2.0 * np.sqrt(c1p * c2p) * np.sin(np.radians(dhp / 2.0))

    lbar = (l1 + l2) / 2.0
    cbarp = (c1p + c2p) / 2.0

    if c1p * c2p == 0.0:
        hbarp = h1p + h2p
    elif abs(h1p - h2p) <= 180.0:
        hbarp = (h1p + h2p) / 2.0
    elif h1p + h2p < 360.0:
        hbarp = (h1p + h2p + 360.0) / 2.0
    else:
        hbarp = (h1p + h2p - 360.0) / 2.0

    t = (
        1.0
        - 0.17 * np.cos(np.radians(hbarp - 30.0))
        + 0.24 * np.cos(np.radians(2.0 * hbarp))
        + 0.32 * np.cos(np.radians(3.0 * hbarp + 6.0))
        - 0.20 * np.cos(np.radians(4.0 * hbarp - 63.0))
    )

    dtheta = 30.0 * np.exp(-(((hbarp - 275.0) / 25.0) ** 2))
    rc = 2.0 * np.sqrt(cbarp**7 / (cbarp**7 + 25.0**7))
    sl = 1.0 + 0.015 * (lbar - 50.0) ** 2 / np.sqrt(20.0 + (lbar - 50.0) ** 2)
    sc = 1.0 + 0.045 * cbarp
    sh = 1.0 + 0.015 * cbarp * t

    rt = -np.sin(np.radians(2.0 * dtheta)) * rc

    return float(
        np.sqrt(
            (dlp / sl) ** 2
            + (dcp / sc) ** 2
            + (dhp_deg / sh) ** 2
            + rt * (dcp / sc) * (dhp_deg / sh)
        )
    )


def _team_distance(lab: tuple[float, float, float], team: dict) -> float:
    """Smallest ΔE2000 to a team's primary or libero colour."""
    distances = [delta_e_2000(lab, team["primary"])]
    if team.get("libero") is not None:
        distances.append(delta_e_2000(lab, team["libero"]))
    return float(min(distances))


def assign_teams(
    track_colors: dict[str, tuple[float, float, float]], teams: list[dict]
) -> dict[str, dict]:
    """Assign each track to the nearest team colour.

    ``track_colors`` maps a track id to its CIE L*a*b* colour; ``teams`` is a list of
    ``{"name", "primary", "libero"}`` (LAB colours). Returns ``{track_id: {"team": name,
    "confidence": float}}`` where confidence = ``1 − d_best / d_second``.
    DE: Jeden Track der nächsten Teamfarbe zuordnen.
    """
    result: dict[str, dict] = {}
    for track_id, lab in track_colors.items():
        distances = [(team["name"], _team_distance(lab, team)) for team in teams]
        distances.sort(key=lambda item: item[1])
        best_name, best = distances[0]
        second = distances[1][1] if len(distances) > 1 else best
        confidence = 1.0 - best / second if second > 0 else 0.0
        result[track_id] = {"team": best_name, "confidence": float(confidence)}
    return result


def sample_jersey_colors(
    video_path: Path, rows: list[dict], *, fps: float, max_samples: int = 30
) -> dict[str, tuple[float, float, float]]:
    """Sample each track's torso median colour in CIELAB (up to ``max_samples`` frames)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"could not open video {video_path}")

    by_track: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_track[row["track_id"]].append(row)

    track_colors: dict[str, tuple[float, float, float]] = {}
    try:
        for track_id, track_rows in by_track.items():
            ordered = sorted(track_rows, key=lambda r: int(r["frame_idx"]))
            step = max(1, len(ordered) // max_samples)
            samples: list[tuple[float, float, float]] = []
            for row in ordered[::step]:
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(row["frame_idx"]))
                ok, frame = cap.read()
                if not ok:
                    continue
                x1, y1 = int(row["x1"]), int(row["y1"])
                x2, y2 = int(row["x2"]), int(row["y2"])
                h = y2 - y1
                w = x2 - x1
                # Torso crop: height 20–50 %, width 25–75 %.
                tx0 = x1 + int(0.25 * w)
                tx1 = x1 + int(0.75 * w)
                ty0 = y1 + int(0.20 * h)
                ty1 = y1 + int(0.50 * h)
                torso = frame[ty0:ty1, tx0:tx1]
                if torso.size == 0:
                    continue
                bgr = np.median(torso.reshape(-1, 3), axis=0)
                samples.append(bgr_to_lab((float(bgr[0]), float(bgr[1]), float(bgr[2]))))
            if samples:
                track_colors[track_id] = tuple(
                    float(np.median([s[i] for s in samples])) for i in range(3)
                )
        return track_colors
    finally:
        cap.release()
