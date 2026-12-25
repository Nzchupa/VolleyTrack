"""Moments between the found rallies that may be a missed rally (SPEC §5.8d).

A short rally (ace, serve into the net) hardly moves anybody, so the activity signal passes it
by. Here only the long pauses are searched again, with a lower bar and with the ball. What comes
out is a hint for the check against the real score, never a rally by itself.
DE: Momente zwischen den gefundenen Ballwechseln, die ein übersehener sein könnten. Bei einem
kurzen Ballwechsel (Ass, Netzaufschlag) bewegt sich kaum jemand. Nur lange Pausen werden noch
einmal mit niedrigerer Schwelle und mit dem Ball durchsucht. Das Ergebnis ist ein Hinweis für
den Abgleich mit dem echten Spielstand, nie selbst ein Ballwechsel.
"""

from __future__ import annotations

from collections.abc import Sequence
from statistics import median

from volleytrack.cv.rallies import detect_rallies

# Usual time between two rallies until enough pauses of this video are known.
# DE: Übliche Pause zwischen zwei Ballwechseln, bis genug Pausen dieses Videos bekannt sind.
USUAL_PAUSE_S = 20.0
MIN_PAUSES = 5
# A longer pause is a set break or a time-out and says nothing about the usual one.
# DE: Längere Pausen sind Satzpausen oder Auszeiten und sagen nichts über die übliche.
LONGEST_PAUSE_S = 60.0
# A pause this many times the usual one has room for a rally.
# DE: Ab diesem Vielfachen der üblichen Pause passt ein Ballwechsel hinein.
ROOM = 1.5
# Before the first and after the last rally of a video: beyond this it is warm-up or goodbye.
# DE: Vor dem ersten und nach dem letzten Ballwechsel: weiter weg ist Einspielen oder Abschied.
EDGE_S = 60.0
# Steps to and from the place still belong to the neighbours.
# DE: Schritte auf den Platz und zurück gehören noch zu den Nachbarn.
CLEAR_S = 1.0
BALL_GAP_S = 1.0
MIN_LENGTH_S = 1.0
MAX_LENGTH_S = 40.0
# Longest first; a set break with a warm-up must not flood the list.
# DE: Längste zuerst; eine Satzpause mit Einschlagen darf die Liste nicht fluten.
MAX_PER_PAUSE = 4

Span = tuple[int, int]


def usual_pause_s(pauses_s: Sequence[float]) -> float:
    """Typical time between two rallies (DE: typische Zeit zwischen zwei Ballwechseln)."""
    normal = [p for p in pauses_s if 0 < p <= LONGEST_PAUSE_S]
    return median(normal) if len(normal) >= MIN_PAUSES else USUAL_PAUSE_S


def long_pauses(rallies: Sequence[Span], *, fps: float, last_frame: int) -> list[Span]:
    """Pauses with room for a rally, the ends of the video included (rallies in order).

    DE: Pausen mit Platz für einen Ballwechsel, auch am Anfang und Ende des Videos.
    """
    if not rallies:
        return []
    between = [(a[1], b[0]) for a, b in zip(rallies[:-1], rallies[1:], strict=True)]
    enough = ROOM * usual_pause_s([(hi - lo) / fps for lo, hi in between]) * fps
    edge = round(EDGE_S * fps)
    first, last = rallies[0][0], rallies[-1][1]
    ends = [(max(0, first - edge), first), (last, min(last_frame, last + edge))]
    clear = round(CLEAR_S * fps)
    out = [span for span in between if span[1] - span[0] >= enough] + ends
    return sorted((lo + clear, hi - clear) for lo, hi in out if hi - lo > 4 * clear)


def quiet_rallies(
    pauses: Sequence[Span], activity: dict[int, float], ball_frames: Sequence[int], *, fps: float
) -> list[Span]:
    """Stretches of these pauses where people moved together or a ball was in play.

    ``ball_frames``: frames with a seen ball, in order.
    DE: Abschnitte dieser Pausen, in denen sich viele bewegten oder ein Ball zu sehen war.
    """
    out: list[Span] = []
    for lo, hi in pauses:
        moved = detect_rallies(
            {frame: value for frame, value in activity.items() if lo <= frame <= hi},
            fps=fps,
            start_threshold=0.9,
            end_threshold=0.6,
            start_duration_s=0.5,
            end_duration_s=1.0,
            min_rally_s=MIN_LENGTH_S,
        )
        spans = [(r.frame_start, r.frame_end) for r in moved]
        spans += _runs([f for f in ball_frames if lo <= f <= hi], fps)
        joined = [s for s in _joined(spans) if s[1] - s[0] <= MAX_LENGTH_S * fps]
        out += sorted(sorted(joined, key=lambda s: s[0] - s[1])[:MAX_PER_PAUSE])
    return out


def _runs(frames: Sequence[int], fps: float) -> list[Span]:
    """Stretches where the ball was seen without a long gap (DE: Ball ohne lange Lücke)."""
    runs: list[list[int]] = []
    for frame in frames:
        if runs and frame - runs[-1][1] <= BALL_GAP_S * fps:
            runs[-1][1] = frame
        else:
            runs.append([frame, frame])
    return [(a, b) for a, b in runs if b - a >= MIN_LENGTH_S * fps]


def _joined(spans: Sequence[Span]) -> list[Span]:
    out: list[Span] = []
    for start, end in sorted(spans):
        if out and start <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out
