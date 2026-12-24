"""Who stands on the court at one moment, and which numbers they wear (SPEC §5.6d, D62).

Helps the owner mark the players at the start of a set: a short stretch of the video around
that frame is tracked and read like a whole match (``cv/appearance.py``), and every player on
the frame gets the number read off the jersey anywhere in the stretch. All of it is only a
suggestion; nothing counts until the owner confirms it.
DE: Wer in einem Moment auf dem Feld steht und welche Nummer er trägt. Hilft beim Markieren der
Spieler am Satzbeginn: ein kurzes Stück Video um diesen Frame wird verfolgt und gelesen wie ein
ganzes Spiel; jeder Spieler im Frame bekommt die irgendwo im Stück gelesene Nummer. Alles ist
nur ein Vorschlag und zählt erst, wenn der Besitzer ihn bestätigt.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import av
import numpy as np

from volleytrack.cv.appearance import TrackLook
from volleytrack.cv.geometry import COURT_LENGTH_M, COURT_WIDTH_M, NET_Y_M, Court
from volleytrack.cv.identity import TEAM_CAPACITY, make_tracklets
from volleytrack.cv.jersey import best_number
from volleytrack.cv.keypoints import foot_points_px
from volleytrack.cv.postprocess import foot_points
from volleytrack.cv.recognise import (
    NUMBER_EVIDENCE,
    NUMBER_SHARE,
    group_players,
    people_of,
    sides_by_look,
)
from volleytrack.cv.rows import Rows
from volleytrack.cv.teams import net_sides

# The stretch looked at, around the frame. Before the serve players walk about and turn, so
# the seconds before it show numbers as well.
# DE: Das angesehene Stück um den Frame. Vor dem Aufschlag gehen und drehen sich die Spieler,
# also zeigen auch die Sekunden davor Nummern.
BEFORE_S = 15.0
AFTER_S = 60.0
# Pictures per second: enough for ByteTrack to follow a running player.
# DE: Bilder pro Sekunde: genug, damit ByteTrack einem laufenden Spieler folgt.
SAMPLES_PER_S = 12.5
# A player hidden on the frame itself still counts when seen this close to it.
# DE: Wer im Frame selbst verdeckt ist, zählt, wenn er so nah daran zu sehen ist.
AT_FRAME_S = 0.5
PER_SIDE = 6
# A number read less often than one that processing would trust is still worth asking about.
# DE: Auch eine seltener gelesene Nummer, der die Verarbeitung nicht traut, ist eine Frage wert.
ASK_EVIDENCE = 1.2
ASK_SHARE = 0.5


@dataclass
class Starter:
    """A player standing on the frame (feet in picture pixels), with the number read, if any.

    DE: Ein Spieler im Frame (Füße in Bildpixeln), mit der gelesenen Nummer, falls vorhanden.
    """

    x_px: float
    y_px: float
    side: str  # "near" | "far"
    number: int | None
    sure: bool  # read often, and also on the very track standing on the frame


@dataclass
class _Standing:
    track_nos: list[int]  # everything seen of this player in the stretch
    at_no: int  # the track on the frame itself
    feet: np.ndarray
    rank: tuple[bool, float]


def window_frames(frame_idx: int, fps: float, frames: int) -> tuple[int, int]:
    """First and last frame of the stretch to look at (DE: erster und letzter Frame)."""
    first = max(0, frame_idx - round(BEFORE_S * fps))
    last = min(max(0, frames - 1), frame_idx + round(AFTER_S * fps))
    return first, max(first, last)


def cut_window(src: Path, out: Path, first: int, last: int, *, fps: float) -> int:
    """Copy the stretch out of the proxy without re-encoding; returns its first frame.

    A copy can only begin at a key frame, so it may start a little before ``first``. The
    proxy has a constant frame rate, which makes frame numbers and times exchangeable.
    DE: Das Stück ohne Neukodierung aus dem Proxy kopieren; liefert dessen ersten Frame. Eine
    Kopie beginnt an einem Keyframe, also evtl. etwas vor ``first``. Der Proxy hat eine
    konstante Bildrate, daher sind Framenummer und Zeit austauschbar.
    """
    with av.open(str(src)) as source, av.open(str(out), "w") as target:
        stream = source.streams.video[0]
        base = stream.time_base
        assert base is not None
        origin = stream.start_time or 0
        copy = target.add_stream_from_template(stream)
        source.seek(origin + round(first / fps / base), stream=stream, backward=True)
        start: int | None = None
        for packet in source.demux(stream):
            if packet.pts is None or packet.dts is None:
                continue
            if start is None:
                if not packet.is_keyframe:
                    continue
                start = packet.pts
            # Whole groups of pictures only: frames shown before the end may be stored later.
            # DE: Nur ganze Bildgruppen: vor dem Ende gezeigte Frames können später stehen.
            if packet.is_keyframe and float((packet.pts - origin) * base) * fps > last + 0.5:
                break
            packet.pts -= start
            packet.dts -= start
            packet.stream = copy
            target.mux(packet)
        if start is None:
            raise ValueError("the video has no frames there")
        return round(float((start - origin) * base) * fps)


def find_starters(
    rows: Rows,
    looks: dict[int, TrackLook],
    court: Court,
    *,
    frame_idx: int,
    fps: float,
) -> list[Starter]:
    """The players on the court at ``frame_idx``, at most six per side.

    ``rows`` are the tracks of the stretch that belong to players (bench, spectators and
    referees already left out), ``looks`` what was seen on them.
    DE: Die Spieler auf dem Feld bei ``frame_idx``, höchstens sechs je Seite. ``rows``: die
    Spieler-Tracks des Stücks (ohne Bank, Publikum, Schiedsrichter), ``looks``: ihr Aussehen.
    """
    if not len(rows):
        return []
    by_track = {no: track.sorted_by("frame_idx") for no, track in rows.groups("track_no").items()}
    xy = {no: foot_points(track, court) for no, track in by_track.items()}
    sides = net_sides({str(no): (by_track[no].column("t_s"), *xy[no]) for no in by_track})
    near = {no: sides[str(no)] for no in by_track}
    tracklets = make_tracklets(by_track, xy, dict.fromkeys(by_track))
    if looks:
        near = sides_by_look(people_of(tracklets, looks), near, {no: xy[no][1] for no in by_track})

    found: list[Starter] = []
    for side in ("near", "far"):
        members = [t for t in tracklets if near[t.track_no] == (side == "near")]
        groups = [g.track_nos for g in group_players(people_of(members, looks), TEAM_CAPACITY)]
        # Somebody standing there counts even when the grouping found no place for them.
        # DE: Wer dort steht, zählt, auch wenn die Gruppierung keinen Platz für ihn fand.
        placed = {no for group in groups for no in group}
        groups += [[t.track_no] for t in members if t.track_no not in placed]
        court_s = {t.track_no: t.court_s for t in members}
        ranked: list[_Standing] = []
        for track_nos in groups:
            at = _at_frame(track_nos, by_track, frame_idx, fps)
            if at is None:
                continue
            feet, on_court = _feet(at, court, side)
            time_on = sum(court_s[no] for no in track_nos)
            ranked.append(
                _Standing(track_nos, int(at.column("track_no")[0]), feet, (on_court, time_on))
            )
        ranked.sort(key=lambda standing: standing.rank, reverse=True)
        found += _numbered(ranked[:PER_SIDE], looks, side)
    return found


def _at_frame(
    track_nos: list[int], by_track: dict[int, Rows], frame_idx: int, fps: float
) -> Rows | None:
    """The box of a player closest in time to the frame (DE: zeitlich nächste Box)."""
    best: tuple[int, Rows] | None = None
    for no in track_nos:
        gaps = np.abs(by_track[no].column("frame_idx").astype(np.int64) - frame_idx)
        k = int(np.argmin(gaps))
        if gaps[k] <= AT_FRAME_S * fps and (best is None or gaps[k] < best[0]):
            best = int(gaps[k]), by_track[no].take(np.array([k]))
    return best[1] if best else None


def _feet(row: Rows, court: Court, side: str) -> tuple[np.ndarray, bool]:
    """Feet in the picture, and whether they are on the player's own half of the court.

    DE: Füße im Bild, und ob sie auf der eigenen Feldhälfte stehen.
    """
    boxes = np.column_stack([row.column(name) for name in ("x1", "y1", "x2", "y2")])
    kp = row.column("kp") if "kp" in row else None
    feet = foot_points_px(boxes.astype(np.float64), kp)[0]
    xs, ys = foot_points(row, court)
    # Half a metre of doubt, as a foot point on the line is not exact.
    # DE: Ein halber Meter Zweifel, ein Fußpunkt auf der Linie ist nicht genau.
    low, high = (0.0, NET_Y_M) if side == "near" else (NET_Y_M, COURT_LENGTH_M)
    inside = -0.5 <= xs[0] <= COURT_WIDTH_M + 0.5 and low - 0.5 <= ys[0] <= high + 0.5
    return feet, bool(inside)


def _numbered(ranked: list[_Standing], looks: dict[int, TrackLook], side: str) -> list[Starter]:
    """Starters with their numbers; one number goes to the player it was read on most.

    A number only read on other tracks, joined by looks, is never sure: in the far half team
    mates look alike, and there it was sometimes a neighbour's.
    DE: Spieler mit Nummern; eine Nummer bekommt der, bei dem sie am öftesten gelesen wurde.
    Eine nur auf anderen, nach Aussehen verbundenen Tracks gelesene Nummer gilt nie als sicher:
    in der hinteren Hälfte sehen sich Mitspieler ähnlich, und es war manchmal die des Nachbarn.
    """
    read: list[tuple[int, float, float]] = []
    for standing in ranked:
        votes: dict[int, float] = defaultdict(float)
        for no in standing.track_nos:
            for number, chance in (looks[no].numbers if no in looks else {}).items():
                votes[number] += chance
        read.append(best_number(votes))
    owner: dict[int, int] = {}
    for k, (number, evidence, share) in enumerate(read):
        if evidence < ASK_EVIDENCE or share < ASK_SHARE:
            continue
        if number not in owner or evidence > read[owner[number]][1]:
            owner[number] = k
    found = []
    for k, standing in enumerate(ranked):
        number, evidence, share = read[k]
        mine = owner.get(number) == k
        here = looks[standing.at_no].numbers if standing.at_no in looks else {}
        found.append(
            Starter(
                x_px=float(standing.feet[0]),
                y_px=float(standing.feet[1]),
                side=side,
                number=number if mine else None,
                sure=mine
                and evidence >= NUMBER_EVIDENCE
                and share >= NUMBER_SHARE
                and number in here,
            )
        )
    return found
