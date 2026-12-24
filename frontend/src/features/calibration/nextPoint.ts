import { COURT_POINTS } from '@/lib/court'

/** The next point to ask for: the first missing one after `after`, then from the beginning. */
export function nextPoint(placed: string[], after: string | null): string | null {
  const names = COURT_POINTS.map((point) => point.name)
  const at = after === null ? 0 : names.indexOf(after) + 1
  const order = [...names.slice(at), ...names.slice(0, at)]
  return order.find((name) => name !== after && !placed.includes(name)) ?? null
}
