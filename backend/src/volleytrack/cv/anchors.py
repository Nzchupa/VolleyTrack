"""Player anchors: players clicked by the owner on one frame (SPEC §5.6c).

On the calibration frame (or the first frame of a set) the owner clicks each player's
feet and may type the jersey number. The clicks are used three ways, all pure functions:

1. Tracking: detections near a click get a confidence boost for a short window, so a
   weak, half-hidden far player still starts a track (``boost_confidences``).
2. Identities: each click is matched to the raw track standing there
   (``match_anchors_to_tracks``); the stitching keeps those tracks apart and the slot
   gets the clicked number.
3. Lineup: the clicked court positions give the starting zones 1–6 (``lineup_zones``).

DE: Spieler-Anker: vom Besitzer auf einem Frame angeklickte Spieler. Die Klicks stärken
schwache Erkennungen beim Tracking, werden Roh-Tracks zugeordnet (Slots + Nummern) und
liefern die Startzonen 1–6.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

from volleytrack.cv.geometry import NET_Y_M, Court, CourtMap
from volleytrack.cv.keypoints import foot_point
from volleytrack.cv.lineup import match_slots_to_zones
from volleytrack.cv.rows import Rows

# Detections near a click are raised to at least this confidence, above ByteTrack's
# start threshold, so the track starts even when the model is unsure.
# DE: Erkennungen nahe einem Klick werden mindestens auf diese Konfidenz angehoben
# (über der Startschwelle von ByteTrack).
ANCHOR_CONF = 0.6
# Seconds around the anchor frame in which the boost applies (players stand still
# before a serve; the track then holds on through ByteTrack's low-score stage).
# DE: Sekunden um den Anker-Frame, in denen die Anhebung gilt.
BOOST_WINDOW_S = 1.0
# A click matches a box when it lies inside the box grown by this share of its size.
# DE: Ein Klick passt zu einer Box, wenn er in der um diesen Anteil vergrößerten Box liegt.
BOX_GROW = 0.15
# Rows this far (seconds) from the anchor frame still count when matching to tracks
# (stride 2 skips frames; a track may start a few frames late).
# DE: So weit (Sekunden) vom Anker-Frame entfernte Zeilen zählen noch beim Zuordnen.
MATCH_WINDOW_S = 0.5


@dataclass(frozen=True)
class Anchor:
    key: str  # unique per anchor (DB id)
    frame_idx: int
    x_px: float
    y_px: float


def court_xy(homography: Court, x_px: float, y_px: float) -> tuple[float, float]:
    """Court metres of a clicked foot point.

    DE: Feldposition (Meter) eines angeklickten Fußpunkts.
    """
    point = CourtMap.of(homography).to_court([[x_px, y_px]])[0]
    return float(point[0]), float(point[1])


def side_of(y_m: float) -> str:
    """ "near" for the half with y < 9 m (camera side), else "far"."""
    return "near" if y_m < NET_Y_M else "far"


def _click_cost(box: np.ndarray, foot: tuple[float, float], x: float, y: float) -> float | None:
    """Distance of a click to a box's foot point in box heights, None if outside the box.

    DE: Abstand des Klicks zum Fußpunkt in Boxhöhen, None außerhalb der Box.
    """
    x1, y1, x2, y2 = (float(v) for v in box[:4])
    w, h = max(x2 - x1, 1.0), max(y2 - y1, 1.0)
    gx, gy = BOX_GROW * w, BOX_GROW * h
    if not (x1 - gx <= x <= x2 + gx and y1 - gy <= y <= y2 + gy):
        return None
    return float(np.hypot(x - foot[0], y - foot[1])) / h


def boost_confidences(
    xyxy: np.ndarray, conf: np.ndarray, clicks: list[tuple[float, float]]
) -> np.ndarray:
    """Return ``conf`` with the best box for each click raised to ``ANCHOR_CONF``.

    Each click picks at most one box (the one whose foot point is closest, measured in box
    heights) and each box serves at most one click. The input array is not modified.
    DE: ``conf`` zurückgeben, in der je Klick die beste Box auf ``ANCHOR_CONF`` angehoben
    ist; je Klick höchstens eine Box, je Box höchstens ein Klick. Eingabe bleibt unverändert.
    """
    out = np.array(conf, dtype=np.float32, copy=True)
    if len(xyxy) == 0 or not clicks:
        return out
    big = 1e9
    cost = np.full((len(clicks), len(xyxy)), big)
    for j, box in enumerate(xyxy):
        foot = ((float(box[0]) + float(box[2])) / 2.0, float(box[3]))
        for i, (x, y) in enumerate(clicks):
            c = _click_cost(box, foot, x, y)
            if c is not None:
                cost[i, j] = c
    rows, cols = linear_sum_assignment(cost)
    for i, j in zip(rows, cols, strict=True):
        if cost[i, j] < big:
            out[j] = max(float(out[j]), ANCHOR_CONF)
    return out


def clicks_by_frame(
    anchors: list[Anchor], *, window_frames: int
) -> dict[int, list[tuple[float, float]]]:
    """Frame → clicks active on it (each anchor covers ``frame ± window_frames``).

    DE: Frame → aktive Klicks (jeder Anker gilt für ``Frame ± window_frames``).
    """
    out: dict[int, list[tuple[float, float]]] = {}
    for anchor in anchors:
        for frame in range(anchor.frame_idx - window_frames, anchor.frame_idx + window_frames + 1):
            out.setdefault(frame, []).append((anchor.x_px, anchor.y_px))
    return out


def match_anchors_to_tracks(
    rows: Rows | list[dict], anchors: list[Anchor], *, window_frames: int
) -> dict[str, int]:
    """Return ``anchor key → track_no`` of the raw track standing at each click.

    For every track the row closest in time to the anchor frame (within
    ``window_frames``) is compared with the click; clicks and tracks are then matched
    one-to-one per anchor frame (Hungarian), so two clicks never take the same track.
    DE: ``Anker → track_no`` des Roh-Tracks am Klick. Je Track die zeitlich nächste
    Zeile; Zuordnung je Anker-Frame eins-zu-eins (Ungarische Methode).
    """
    by_frame: dict[int, list[Anchor]] = {}
    for anchor in anchors:
        by_frame.setdefault(anchor.frame_idx, []).append(anchor)

    rows = Rows.of(rows)
    result: dict[str, int] = {}
    for frame, group in by_frame.items():
        nearest: dict[int, dict] = {}
        if not len(rows):
            continue
        close = np.abs(rows.column("frame_idx").astype(np.int64) - frame) <= window_frames
        for row in rows.take(close):
            d = abs(int(row["frame_idx"]) - frame)
            no = int(row["track_no"])
            best = nearest.get(no)
            if best is None or d < abs(int(best["frame_idx"]) - frame):
                nearest[no] = row
        if not nearest:
            continue
        track_nos = sorted(nearest)
        big = 1e9
        cost = np.full((len(group), len(track_nos)), big)
        for j, no in enumerate(track_nos):
            row = nearest[no]
            box = np.array([row["x1"], row["y1"], row["x2"], row["y2"]], dtype=np.float64)
            foot = foot_point(row)
            for i, anchor in enumerate(group):
                c = _click_cost(box, foot, anchor.x_px, anchor.y_px)
                if c is not None:
                    cost[i, j] = c
        rows_idx, cols_idx = linear_sum_assignment(cost)
        for i, j in zip(rows_idx, cols_idx, strict=True):
            if cost[i, j] < big:
                result[group[i].key] = track_nos[j]
    return result


def lineup_zones(
    positions: dict[str, tuple[float, float]], numbers: dict[str, int]
) -> dict[str, int]:
    """Zones "1"–"6" → jersey number from the clicked court positions of one team.

    ``positions`` maps an anchor key to court metres; only anchors with a number count.
    The relative order on court decides the zones (same matching as for slots).
    DE: Zonen "1"–"6" → Rückennummer aus den angeklickten Positionen eines Teams.
    """
    numbered = {key: xy for key, xy in positions.items() if key in numbers}
    return {str(zone): numbers[key] for key, zone in match_slots_to_zones(numbered).items()}
