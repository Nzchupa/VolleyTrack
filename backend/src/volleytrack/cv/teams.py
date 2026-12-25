"""Jersey colour sampling and team assignment (SPEC §5.6).

Colours are compared in CIELAB using ΔE2000. Team assignment picks the nearest team
colour and computes a confidence ``1 − d_best / d_second``. A k-means fallback covers
the case where no team colours are known.
DE: Trikotfarben-Sampling und Teamzuordnung (SPEC §5.6).
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np

from volleytrack.cv.geometry import NET_Y_M
from volleytrack.cv.keypoints import torso_rect
from volleytrack.cv.rows import Rows

# Frames looked at per track. DE: Betrachtete Frames je Track.
MAX_COLOUR_SAMPLES = 30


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


# A jersey colour must be at least this clear to overrule the side of the net. Teams
# change sides between sets (also inside one video); a clear colour catches that, a
# vague one (both teams in similar kits) must not move a player across the net.
# DE: So eindeutig muss die Trikotfarbe sein, um die Netzseite zu überstimmen. Teams
# wechseln zwischen Sätzen die Seite; eine klare Farbe erkennt das, eine unklare
# (ähnliche Trikots) darf niemanden über das Netz verschieben.
COLOUR_OVERRIDE_CONFIDENCE = 0.4
# ... and the two team colours must differ by at least this much (ΔE2000) for the track:
# the ratio above is unstable when both distances are tiny (two black kits).
# DE: ... und beide Teamfarben müssen sich für den Track um mindestens so viel (ΔE2000)
# unterscheiden: das Verhältnis ist instabil, wenn beide Abstände winzig sind.
COLOUR_OVERRIDE_MIN_GAP = 10.0
# The colours must first tell the two halves apart: around that time at least this share of the
# clearly coloured tracks of each half agree with the side, or as many disagree on both (the
# teams have switched). Colours entered wrongly put both teams into one instead.
# DE: Die Farben müssen erst die Hälften unterscheiden: zu dieser Zeit passt in jeder Hälfte
# mindestens dieser Anteil der klar gefärbten Tracks zur Seite, oder in beiden ebenso viele
# nicht (Seitenwechsel). Falsch eingetragene Farben stecken dagegen beide in ein Team.
COLOURS_TELL_SHARE = 0.7
COLOURS_WINDOW_S = 60.0
# Confidence reported when the team comes from the side of the net alone.
# DE: Gemeldete Konfidenz, wenn das Team nur aus der Netzseite kommt.
SIDE_CONFIDENCE = 0.5


# Foot points this close to the net do not tell the side: a player at the net stands on
# the centre line, and a few centimetres of foot-point error flip the side.
# DE: So nah am Netz sagt der Fußpunkt die Seite nicht: wer am Netz steht, steht auf der
# Mittellinie, wenige Zentimeter Fehler kippen die Seite.
NET_UNSURE_M = 1.5
# A track seen only at the net takes the side of a neighbouring track that ends or starts
# this close in time and space (the same player before/after a lost box).
# DE: Ein nur am Netz gesehener Track übernimmt die Seite eines Nachbar-Tracks, der so
# nah in Zeit und Raum endet oder beginnt (derselbe Spieler vor/nach einem Box-Verlust).
NEIGHBOUR_MAX_GAP_S = 3.0
NEIGHBOUR_MAX_DIST_M = 2.5


def net_sides(tracks: dict[str, tuple[np.ndarray, np.ndarray, np.ndarray]]) -> dict[str, bool]:
    """Side of the net per track: True = near (y < 9 m).

    ``tracks`` maps a track id to ``(t_s, x_m, y_m)`` arrays in time order. The side is the
    median y of the foot points at least ``NET_UNSURE_M`` from the net. A track that never
    gets that far (a blocker at the net) takes the side of the closest track ending before
    it or starting after it (≤ 3 s, ≤ 2.5 m); without one, the median of all its points.
    DE: Netzseite je Track (True = vorn). Median-y der Fußpunkte ≥ 1,5 m vom Netz; ein
    Track nur am Netz übernimmt die Seite des nächsten Nachbar-Tracks, sonst Median aller.
    """
    sure: dict[str, bool] = {}
    unsure: list[str] = []
    for track_id, (_t, _x, ys) in tracks.items():
        far = ys[np.abs(ys - NET_Y_M) >= NET_UNSURE_M]
        if len(far):
            sure[track_id] = float(np.median(far)) < NET_Y_M
        else:
            unsure.append(track_id)

    result = dict(sure)
    for track_id in unsure:
        ts, xs, ys = tracks[track_id]
        best: tuple[float, bool] | None = None
        for other_id, near in sure.items():
            ot, ox, oy = tracks[other_id]
            # Other ends before this starts, or starts after this ends.
            # DE: Der andere endet vorher oder beginnt nachher.
            for gap, (ax, ay), (bx, by) in (
                (ts[0] - ot[-1], (ox[-1], oy[-1]), (xs[0], ys[0])),
                (ot[0] - ts[-1], (xs[-1], ys[-1]), (ox[0], oy[0])),
            ):
                if not 0 <= gap <= NEIGHBOUR_MAX_GAP_S:
                    continue
                dist = float(np.hypot(ax - bx, ay - by))
                if dist > NEIGHBOUR_MAX_DIST_M:
                    continue
                score = dist + gap
                if best is None or score < best[0]:
                    best = (score, near)
        result[track_id] = best[1] if best else float(np.median(ys)) < NET_Y_M
    return result


def assign_teams_by_side(
    track_near: dict[str, bool],
    track_colors: dict[str, tuple[float, float, float]],
    team_a: dict,
    team_b: dict,
    near_team: str | None = None,
    times_s: dict[str, float] | None = None,
) -> dict[str, dict]:
    """Assign tracks to the two teams of an event by side of the net, checked by colour.

    During play the two teams never share a half, so the side of the net (``track_near``:
    median foot point at y < 9) separates them even when both wear similar kits. Which
    team is near comes from the calibration (``near_team``), else from the colours of
    each half. A clear colour match (confidence ≥ 0.4) for the other team still wins,
    so a side switch inside the video is followed when the kits differ, but only while the
    colours tell the halves apart at all (``times_s``: when each track was seen).
    ``team_a``/``team_b`` are ``{"name", "primary", "libero"}`` as in ``assign_teams``.
    DE: Tracks den zwei Teams nach Netzseite zuordnen, mit Farbe geprüft. Wer vorn ist,
    kommt aus der Kalibrierung, sonst aus den Farben je Hälfte; eine klare Farbe des
    anderen Teams gewinnt (Seitenwechsel bei unterschiedlichen Trikots), solange die
    Farben die Hälften überhaupt unterscheiden.
    """
    names = (team_a["name"], team_b["name"])
    by_colour = assign_teams(track_colors, [team_a, team_b]) if track_colors else {}
    if near_team in names:
        near_name = near_team
    else:
        # Sum of colour distances for both ways of putting the teams on the halves.
        # DE: Summe der Farbabstände für beide Möglichkeiten, die Teams zu verteilen.
        cost = [0.0, 0.0]
        for track_id, near in track_near.items():
            lab = track_colors.get(track_id)
            if lab is None:
                continue
            d_a, d_b = _team_distance(lab, team_a), _team_distance(lab, team_b)
            cost[0] += d_a if near else d_b
            cost[1] += d_b if near else d_a
        near_name = names[0] if cost[0] <= cost[1] else names[1]
    far_name = names[1] if near_name == names[0] else names[0]

    side_team = {no: near_name if near else far_name for no, near in track_near.items()}
    # Tracks with a clear colour: does it speak for the team of their half?
    # DE: Tracks mit klarer Farbe: spricht sie für das Team ihrer Hälfte?
    agrees: dict[str, bool] = {}
    for track_id, colour in by_colour.items():
        if track_id not in side_team or colour["confidence"] < COLOUR_OVERRIDE_CONFIDENCE:
            continue
        lab = track_colors[track_id]
        if abs(_team_distance(lab, team_a) - _team_distance(lab, team_b)) >= (
            COLOUR_OVERRIDE_MIN_GAP
        ):
            agrees[track_id] = colour["team"] == side_team[track_id]

    result: dict[str, dict] = {}
    for track_id, team in side_team.items():
        colour = by_colour.get(track_id)
        if colour is None or colour["team"] != team:
            if agrees.get(track_id) is False and _colours_tell(
                track_id, agrees, track_near, times_s or {}
            ):
                result[track_id] = colour
            else:
                result[track_id] = {"team": team, "confidence": SIDE_CONFIDENCE}
            continue
        confidence = max(SIDE_CONFIDENCE, colour["confidence"])
        result[track_id] = {"team": team, "confidence": float(confidence)}
    return result


def _colours_tell(
    track_id: str, agrees: dict[str, bool], track_near: dict[str, bool], times_s: dict[str, float]
) -> bool:
    """Whether jersey colours tell the two halves apart around the time of this track.

    DE: Ob die Trikotfarben zur Zeit dieses Tracks die beiden Hälften unterscheiden.
    """
    at = times_s.get(track_id, 0.0)
    halves: dict[bool, list[bool]] = {}
    for other, agree in agrees.items():
        if abs(times_s.get(other, 0.0) - at) <= COLOURS_WINDOW_S:
            halves.setdefault(track_near[other], []).append(agree)
    shares = [sum(votes) / len(votes) for votes in halves.values()]
    return all(s >= COLOURS_TELL_SHARE for s in shares) or all(
        s <= 1 - COLOURS_TELL_SHARE for s in shares
    )


def near_team_of(
    track_near: dict[str, bool], known_teams: dict[str, str], teams: tuple[str, str]
) -> str | None:
    """The team most tracks of the near half already belong to; None when unknown.

    DE: Das Team, zu dem die meisten Tracks der vorderen Hälfte schon gehören; None, wenn
    unbekannt.
    """
    votes = 0
    for track_id, near in track_near.items():
        if known_teams.get(track_id) in teams:
            votes += 1 if (known_teams[track_id] == teams[0]) == near else -1
    return None if votes == 0 else teams[0] if votes > 0 else teams[1]


def _torso_lab(frame: np.ndarray, row: dict) -> tuple[float, float, float] | None:
    # Prefer the area between shoulders and hips from the pose keypoints: a fixed share
    # of the box hits the floor or a neighbour when the player bends or dives.
    # DE: Bevorzugt den Bereich zwischen Schultern und Hüften aus den Pose-Punkten: ein
    # fester Box-Anteil trifft beim Bücken/Hechten Boden oder Nachbarn.
    rect = torso_rect(row)
    if rect is not None:
        tx0, ty0, tx1, ty1 = rect
        tx0, ty0 = max(0, tx0), max(0, ty0)
    else:
        x1, y1 = int(row["x1"]), int(row["y1"])
        x2, y2 = int(row["x2"]), int(row["y2"])
        h = y2 - y1
        w = x2 - x1
        # Torso crop: height 20–50 %, width 25–75 %.
        tx0 = max(0, x1 + int(0.25 * w))
        tx1 = x1 + int(0.75 * w)
        ty0 = max(0, y1 + int(0.20 * h))
        ty1 = y1 + int(0.50 * h)
    torso = frame[ty0:ty1, tx0:tx1]
    if torso.size == 0:
        return None
    bgr = np.median(torso.reshape(-1, 3), axis=0)
    return bgr_to_lab((float(bgr[0]), float(bgr[1]), float(bgr[2])))


def spread_rows(rows: Rows, max_samples: int = MAX_COLOUR_SAMPLES) -> Rows:
    """At most ``max_samples`` rows of a track, spread evenly over its frames.

    DE: Höchstens ``max_samples`` Zeilen eines Tracks, gleichmäßig über seine Frames.
    """
    ordered = rows.sorted_by("frame_idx")
    return ordered[:: max(1, len(ordered) // max_samples)][:max_samples]


def sample_jersey_colors(
    video_path: Path,
    rows: list[dict],
    *,
    fps: float,
    max_samples: int = MAX_COLOUR_SAMPLES,
    progress_callback: Callable[[int, int], None] | None = None,
) -> dict[str, tuple[float, float, float]]:
    """Sample each track's torso median colour in CIELAB (up to ``max_samples`` frames).

    The video is read once, front to back, and only the planned frames are decoded to
    images. Seeking per sample (the old approach) costs ~0.3 s per seek on a 1080p H.264
    proxy and took hours for a few hundred tracks.
    ``progress_callback(frame_idx, last_frame_idx)`` is called about once per second
    of video; it may raise to stop early.
    DE: Torso-Medianfarbe je Track in CIELAB. Das Video wird einmal sequenziell gelesen;
    Suchen pro Sample (alt) kostete ~0,3 s je Sprung und dauerte Stunden.
    """
    by_track: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_track[row["track_id"]].append(row)

    # Plan: frame index → rows to sample in that frame.
    # DE: Plan: Frame-Index → in diesem Frame zu messende Zeilen.
    plan: dict[int, list[dict]] = defaultdict(list)
    for track_rows in by_track.values():
        ordered = sorted(track_rows, key=lambda r: int(r["frame_idx"]))
        step = max(1, len(ordered) // max_samples)
        for row in ordered[::step][:max_samples]:
            plan[int(row["frame_idx"])].append(row)
    if not plan:
        return {}

    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"could not open video {video_path}")

    samples: dict[str, list[tuple[float, float, float]]] = defaultdict(list)
    last_needed = max(plan)
    report_every = max(1, int(round(fps)))
    try:
        # One jump to the first planned frame: after an edit only a short piece is read.
        # DE: Ein Sprung zum ersten Frame: nach einem Edit wird nur ein kurzes Stück gelesen.
        frame_idx = max(0, min(plan) - int(round(fps)))
        if frame_idx > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        while frame_idx <= last_needed and cap.grab():
            planned = plan.get(frame_idx)
            if planned:
                ok, frame = cap.retrieve()
                if ok:
                    for row in planned:
                        lab = _torso_lab(frame, row)
                        if lab is not None:
                            samples[row["track_id"]].append(lab)
            if progress_callback is not None and frame_idx % report_every == 0:
                progress_callback(frame_idx, last_needed)
            frame_idx += 1
    finally:
        cap.release()
    if progress_callback is not None:
        progress_callback(last_needed, last_needed)

    return {
        track_id: tuple(float(np.median([s[i] for s in values])) for i in range(3))
        for track_id, values in samples.items()
        if values
    }
