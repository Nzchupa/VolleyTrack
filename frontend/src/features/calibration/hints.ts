import { COURT_POINTS } from '@/lib/court'

/**
 * Enough points to look for the rest of the court: both ends of one line across it. With fewer
 * the search would be as free as without any (backend `cv/court_lines.py`).
 */
export function canSearchFrom(placed: string[]): boolean {
  const lines = COURT_POINTS.filter((point) => placed.includes(point.name)).map((p) => p.y_m)
  return new Set(lines).size < lines.length
}
