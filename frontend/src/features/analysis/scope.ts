import type { StatsScope } from '@/lib/api'

/** The part of an event as it stands in the address: "", "set:2" or "rally:<id>". */
export function parseScope(part: string): StatsScope {
  const [kind, value] = part.split(':')
  if (kind === 'set' && Number(value) > 0) {
    return { set_no: Number(value) }
  }
  if (kind === 'rally' && value) {
    return { rally_id: value }
  }
  return {}
}

export type Reliability = 'good' | 'fair' | 'poor'

/** Share of a player's time they were seen, not guessed, and what to call it. */
export function reliability(
  visibleS: number,
  estimatedS: number | null | undefined,
): { seen: number; level: Reliability } | null {
  if (estimatedS == null || visibleS <= 0) {
    return null
  }
  const seen = 1 - estimatedS / visibleS
  return { seen, level: seen >= 0.9 ? 'good' : seen >= 0.7 ? 'fair' : 'poor' }
}
