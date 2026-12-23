import type { Rally } from '@/lib/api'

export interface Span {
  start: number
  end: number
}

// Some air around a rally: the walk to the serve before it, the ball rolling away after it,
// and time to press a key for the last action.
// DE: Etwas Luft um den Ballwechsel: Gang zum Aufschlag, Ausrollen und Zeit für die Taste.
const LEAD_S = 1
const TAIL_S = 2

/** What "rallies only" plays: the rallies with a little air, joined where they touch. */
export function playSpans(
  rallies: Pick<Rally, 'frame_start' | 'frame_end'>[],
  fps: number,
): Span[] {
  const spans: Span[] = []
  for (const rally of [...rallies].sort((a, b) => a.frame_start - b.frame_start)) {
    const start = Math.max(0, rally.frame_start / fps - LEAD_S)
    const end = rally.frame_end / fps + TAIL_S
    const last = spans.at(-1)
    if (last && start <= last.end) {
      last.end = Math.max(last.end, end)
    } else {
      spans.push({ start, end })
    }
  }
  return spans
}

/** Seconds of video that the spans cover. */
export function spansLength(spans: Span[], duration: number): number {
  return spans.reduce((sum, { start, end }) => sum + Math.max(0, Math.min(end, duration) - start), 0)
}

/** Where to go on from ``time``: null = play on, a number = jump there, 'end' = no rally left. */
export function skipFrom(spans: Span[], time: number): number | 'end' | null {
  const next = spans.find((span) => span.end > time)
  if (!next) {
    return 'end'
  }
  return next.start > time ? next.start : null
}
