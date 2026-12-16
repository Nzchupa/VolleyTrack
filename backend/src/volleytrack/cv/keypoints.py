"""COCO-17 body keypoints from the pose model, and the points derived from them.

Raw rows carry ``kp``: a flat list of 51 floats ``[x0, y0, c0, x1, y1, c1, …]`` in proxy
pixels (or ``None`` for videos processed before pose detection). Helpers fall back to the
box when a keypoint is missing or uncertain.
DE: COCO-17-Körperpunkte des Pose-Modells und daraus abgeleitete Punkte. Fehlt ein Punkt
oder ist er unsicher, wird auf die Box zurückgegriffen.
"""

from __future__ import annotations

import numpy as np

NUM_KEYPOINTS = 17
KP_LEN = NUM_KEYPOINTS * 3
# A keypoint below this confidence is treated as not visible.
# DE: Ein Punkt unter dieser Konfidenz gilt als nicht sichtbar.
KP_MIN_CONF = 0.3

L_SHOULDER, R_SHOULDER = 5, 6
L_HIP, R_HIP = 11, 12
L_KNEE, R_KNEE = 13, 14
L_ANKLE, R_ANKLE = 15, 16


def as_array(kp) -> np.ndarray | None:
    """``kp`` (flat list / array or None) → (17, 3) array or None."""
    if kp is None:
        return None
    arr = np.asarray(kp, dtype=np.float32)
    if arr.size != KP_LEN:
        return None
    return arr.reshape(NUM_KEYPOINTS, 3)


def _visible(arr: np.ndarray, indices: tuple[int, ...]) -> np.ndarray:
    pts = arr[list(indices)]
    return pts[pts[:, 2] >= KP_MIN_CONF, :2]


def foot_point(row: dict) -> tuple[float, float]:
    """Ground contact point in pixels: mid-ankles, one ankle, or the box bottom-centre.

    Ankles stay on the floor when a box is cut by the frame edge or another player, so
    they give a steadier court position than the box bottom.
    DE: Bodenkontakt in Pixeln: Mitte der Knöchel, ein Knöchel oder Box-Unterkante-Mitte.
    """
    arr = as_array(row.get("kp"))
    if arr is not None:
        ankles = _visible(arr, (L_ANKLE, R_ANKLE))
        if len(ankles):
            x, y = ankles.mean(axis=0)
            return float(x), float(y)
    return (float(row["x1"]) + float(row["x2"])) / 2.0, float(row["y2"])


def torso_center(row: dict) -> tuple[float, float] | None:
    """Centre of the shoulders and hips (the player's anchor point), if visible."""
    arr = as_array(row.get("kp"))
    if arr is None:
        return None
    pts = _visible(arr, (L_SHOULDER, R_SHOULDER, L_HIP, R_HIP))
    if len(pts) < 3:
        return None
    x, y = pts.mean(axis=0)
    return float(x), float(y)


def torso_rect(row: dict) -> tuple[int, int, int, int] | None:
    """Jersey area (x1, y1, x2, y2) between shoulders and hips, shrunk to avoid arms/skin.

    DE: Trikotbereich zwischen Schultern und Hüften, verkleinert (ohne Arme/Haut).
    """
    arr = as_array(row.get("kp"))
    if arr is None:
        return None
    pts = _visible(arr, (L_SHOULDER, R_SHOULDER, L_HIP, R_HIP))
    if len(pts) < 4:
        return None
    x1, y1 = pts.min(axis=0)
    x2, y2 = pts.max(axis=0)
    w, h = x2 - x1, y2 - y1
    if w < 4 or h < 4:
        return None
    return (
        int(x1 + 0.2 * w),
        int(y1 + 0.15 * h),
        int(x2 - 0.2 * w),
        int(y2 - 0.15 * h),
    )


# Thigh height below this share of the torso height = thighs roughly horizontal (sitting).
# A ready/receive stance bends the knees too, but the thighs stay clearly sloped.
# DE: Oberschenkelhöhe unter diesem Anteil der Rumpfhöhe = Oberschenkel etwa waagrecht
# (sitzend). In Annahme-Stellung sind die Oberschenkel deutlich schräg.
SEATED_THIGH_RATIO = 0.35


def is_seated(row: dict) -> bool | None:
    """True if the pose looks seated, False if not, None if shoulders/hips/knees are hidden.

    DE: True bei sitzender Haltung, False sonst, None wenn Schultern/Hüften/Knie verdeckt.
    """
    arr = as_array(row.get("kp"))
    if arr is None:
        return None
    shoulders = _visible(arr, (L_SHOULDER, R_SHOULDER))
    hips = _visible(arr, (L_HIP, R_HIP))
    knees = _visible(arr, (L_KNEE, R_KNEE))
    if not (len(shoulders) and len(hips) and len(knees)):
        return None
    shoulder_y = float(shoulders[:, 1].mean())
    hip_y = float(hips[:, 1].mean())
    knee_y = float(knees[:, 1].mean())
    torso_h = hip_y - shoulder_y
    if torso_h < 4:
        return None  # lying, bent over or too small to judge
    return (knee_y - hip_y) < SEATED_THIGH_RATIO * torso_h


def compact(kp) -> list[int] | None:
    """Keypoints for the overlay: 34 ints ``[x0, y0, x1, y1, …]``, -1 for not visible.

    DE: Punkte fürs Overlay: 34 Ganzzahlen, -1 für nicht sichtbar.
    """
    arr = as_array(kp)
    if arr is None:
        return None
    out: list[int] = []
    for x, y, c in arr:
        if c >= KP_MIN_CONF:
            out.extend((round(float(x)), round(float(y))))
        else:
            out.extend((-1, -1))
    return out
