import type { Reception } from '@/lib/api'

export interface ReceptionSummary {
  total: number
  /** Receptions whose next touch was seen; the shares are of these. */
  rated: number
  counts: Record<0 | 1 | 2 | 3, number>
  /** 0–3; null: nothing was rated. */
  average: number | null
  /** Share of perfect and good ones. */
  positive: number | null
}

export function summarise(receptions: Reception[]): ReceptionSummary {
  const counts = { 0: 0, 1: 0, 2: 0, 3: 0 }
  for (const { quality } of receptions) {
    if (quality !== null) counts[quality] += 1
  }
  const rated = counts[0] + counts[1] + counts[2] + counts[3]
  return {
    total: receptions.length,
    rated,
    counts,
    average: rated ? (counts[1] + 2 * counts[2] + 3 * counts[3]) / rated : null,
    positive: rated ? (counts[2] + counts[3]) / rated : null,
  }
}
