"""Second look at the rallies found from movement: with the ball and the people on court.

People also run when a time-out ends, after a point and when they change places, and nobody
runs for an ace (SPEC §5.8). So here rallies without any play are dropped, a rally begins with
the flight of its serve, and a flight between two rallies becomes a rally of its own.
DE: Zweiter Blick auf die Ballwechsel aus der Bewegung, mit Ball und Personen. Gelaufen wird
auch nach Auszeiten, nach dem Punkt und beim Wechsel, bei einem Ass dagegen kaum. Deshalb
fallen Ballwechsel ohne Spiel weg, ein Ballwechsel beginnt mit dem Flug seines Aufschlags, und
ein Ballflug zwischen zwei Ballwechseln wird zu einem eigenen.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from statistics import median

import numpy as np

from volleytrack.cv.rallies import on_court
from volleytrack.cv.rows import Rows

Span = tuple[int, int]


@dataclass(frozen=True)
class CheckParams:
    # Sightings further apart belong to two flights (DE: getrennte Ballflüge).
    run_gap_s: float = 1.0
    # A single sighting in a pause is a ball rolled back or a false one.
    # DE: Einzelne Sichtungen in der Pause: zurückgerollter oder falscher Ball.
    min_run_s: float = 1.0
    # A serve is in the air at most this long before the others start to run.
    # DE: So lange fliegt der Aufschlag höchstens, bevor die anderen loslaufen.
    serve_gap_s: float = 1.5
    longest_lead_s: float = 7.0
    # After an ace or a net serve only the joy moves people, a little later.
    # DE: Nach Ass oder Netzaufschlag bewegt erst der Jubel die Leute, etwas später.
    joy_gap_s: float = 6.0
    # The ball of the rally before still flies back (DE: Ball des vorigen Ballwechsels).
    clear_s: float = 2.0
    # Nobody serves so soon after a point (DE: so bald nach dem Punkt schlägt niemand auf).
    next_serve_s: float = 6.0
    # Below this share of the usual number the court is empty: time-out, set break.
    # DE: Unter diesem Anteil der üblichen Zahl ist das Feld leer: Auszeit, Satzpause.
    empty_share: float = 1 / 3
    # Ball seen in more than this share of the frames: they do play.
    # DE: Ball in mehr als diesem Anteil der Frames zu sehen: es wird doch gespielt.
    played_share: float = 1 / 3
    # With little to show for it, a rally needs a long flight: balls are also thrown across
    # between two points.
    # DE: Ohne andere Anzeichen braucht ein Ballwechsel einen langen Flug: Bälle werden auch
    # zwischen zwei Punkten zugeworfen.
    own_flight_s: float = 4.0
    longest_pause_s: float = 60.0
    # Coming back from a time-out they hit a few balls first.
    # DE: Nach einer Auszeit werden zuerst ein paar Bälle gespielt.
    back_on_court_s: float = 15.0
    empty_moments: float = 0.1


def people_on_court(positions: Rows | list[dict]) -> dict[int, int]:
    """Visible people on the court per frame (DE: sichtbare Personen auf dem Feld je Frame)."""
    rows = Rows.of(positions)
    if not len(rows):
        return {}
    frames = rows.column("frame_idx")
    here = rows.column("visible").astype(bool) & on_court(rows)
    all_frames, at = np.unique(frames, return_inverse=True)
    counts = np.bincount(at[here], minlength=len(all_frames))
    return dict(zip(all_frames.tolist(), counts.tolist(), strict=True))


def ball_runs(frames: Sequence[int], fps: float, params: CheckParams) -> list[Span]:
    """Stretches in which the ball was seen again and again (DE: Strecken mit Ball)."""
    runs: list[Span] = []
    for frame in frames:
        if runs and frame - runs[-1][1] <= params.run_gap_s * fps:
            runs[-1] = (runs[-1][0], frame)
        else:
            runs.append((frame, frame))
    return [(a, b) for a, b in runs if b - a >= params.min_run_s * fps]


def check_rallies(
    rallies: Sequence[Span],
    ball_frames: Sequence[int],
    on_court_at: dict[int, int],
    *,
    fps: float,
    params: CheckParams | None = None,
) -> list[Span]:
    """Rallies (in order) without the false ones, with their serves and the short ones added.

    ``ball_frames``: frames with a seen ball, in order. Without a ball in most rallies nothing
    is changed: then its absence says nothing.
    DE: Ballwechsel ohne die falschen, mit Aufschlag und mit den kurzen. Fehlt der Ball in den
    meisten Ballwechseln, bleibt alles, wie es ist: dann sagt sein Fehlen nichts.
    """
    params = params or CheckParams()
    ball = np.asarray(ball_frames, dtype=np.int64)

    def seen(lo: int, hi: int) -> int:
        return int(np.searchsorted(ball, hi, "right") - np.searchsorted(ball, lo, "left"))

    if not rallies or 2 * sum(seen(*r) > 0 for r in rallies) < len(rallies):
        return list(rallies)
    runs = ball_runs(ball.tolist(), fps, params)
    before = [_people_before(start, on_court_at, fps) for start, _ in rallies]
    usual = median([n for n in before if n is not None] or [0])

    out: list[Span] = []
    for (start, end), people in zip(rallies, before, strict=True):
        last = out[-1][1] if out else None
        quiet = seen(start, end) == 0
        serve = _serve_before(start, last, runs, quiet, fps, params)
        if serve is not None:
            out.append((serve, end))
            continue
        if people is not None and people < params.empty_share * usual:
            if seen(start, end) < params.played_share * (end - start):
                continue
        soon = last is not None and start - last < params.next_serve_s * fps
        if soon and seen(start, end) < params.own_flight_s * fps:
            continue
        out.append((start, end))
    return _with_short_ones(out, runs, on_court_at, usual, fps, params)


def _people_before(start: int, on_court_at: dict[int, int], fps: float) -> float | None:
    """Usual number on the court just before a rally; None when no frame tells.

    DE: Übliche Zahl auf dem Feld kurz vor einem Ballwechsel; None ohne Frames.
    """
    lo, hi = start - round(3 * fps), start - round(fps)
    counts = [on_court_at[f] for f in range(lo, hi) if f in on_court_at]
    return median(counts) if counts else None


def _serve_before(
    start: int, last: int | None, runs: Sequence[Span], quiet: bool, fps: float, params: CheckParams
) -> int | None:
    """Where the flight that leads into this rally begins (DE: Beginn des Flugs davor)."""
    gap_s = params.joy_gap_s if quiet else params.serve_gap_s
    for first, final in reversed(runs):
        if first >= start:
            continue
        if start - final > gap_s * fps:
            return None
        if start - first > (params.longest_lead_s + (gap_s if quiet else 0)) * fps:
            return None
        if last is not None and first - last < params.clear_s * fps:
            return None
        return first
    return None


def _with_short_ones(
    rallies: list[Span],
    runs: Sequence[Span],
    on_court_at: dict[int, int],
    usual: float,
    fps: float,
    params: CheckParams,
) -> list[Span]:
    """Add long flights in the pauses: rallies in which hardly anybody had to run.

    DE: Lange Flüge in den Pausen ergänzen: Ballwechsel, in denen kaum jemand laufen musste.
    """
    found = list(rallies)
    for (_, lo), (hi, _) in zip(rallies[:-1], rallies[1:], strict=True):
        if hi - lo > params.longest_pause_s * fps:
            continue
        for first, final in runs:
            if first - lo < params.next_serve_s * fps or hi - final < params.next_serve_s * fps:
                continue
            if final - first < params.own_flight_s * fps:
                continue
            counts = [
                on_court_at[f]
                for f in range(first - round(params.back_on_court_s * fps), final)
                if f in on_court_at
            ]
            empty = sum(n < params.empty_share * usual for n in counts)
            if empty <= params.empty_moments * len(counts):
                found.append((first, final))
    return sorted(found)
