import type { ProfileEvent } from '@/lib/api'

// A volleyball season runs from August to July (DE: Saison von August bis Juli).
const FIRST_MONTH = 8

/** "2026/27" for a day in that season, null without a date. */
export function seasonOf(date: string | null): string | null {
  if (!date) {
    return null
  }
  const [year, month] = date.split('-').map(Number)
  const start = month >= FIRST_MONTH ? year : year - 1
  return `${start}/${String((start + 1) % 100).padStart(2, '0')}`
}

/** Seasons with events, newest first. */
export function seasonsOf(events: ProfileEvent[]): string[] {
  return [...new Set(events.map((event) => seasonOf(event.date)))]
    .filter((season): season is string => season !== null)
    .sort()
    .reverse()
}

export interface ProfileFilter {
  season: string
  kind: string
}

/** Empty season or kind = all of them. */
export function filterEvents(events: ProfileEvent[], { season, kind }: ProfileFilter): ProfileEvent[] {
  return events.filter(
    (event) =>
      (!season || seasonOf(event.date) === season) && (!kind || event.kind === kind),
  )
}

/** Movement numbers that may be compared with each other. */
export function movement(event: ProfileEvent): NonNullable<ProfileEvent['stats']> | null {
  return event.outdated ? null : event.stats
}

export interface ProfileTotals {
  events: number
  visibleS: number
  /** Null: no event with numbers that can be compared. */
  distancePerMin: number | null
  maxSpeedMps: number | null
  /** Null: no actions were tagged in any of the events. */
  points: number | null
  errors: number | null
}

export function totals(events: ProfileEvent[]): ProfileTotals {
  const moved = events.map(movement).filter((stats) => stats !== null)
  const tagged = events.map((event) => event.actions).filter((actions) => actions !== null)
  const visibleS = moved.reduce((sum, stats) => sum + stats.visible_s, 0)
  const distanceM = moved.reduce((sum, stats) => sum + stats.distance_m, 0)
  return {
    events: events.length,
    visibleS,
    distancePerMin: visibleS > 0 ? distanceM / (visibleS / 60) : null,
    maxSpeedMps: moved.length > 0 ? Math.max(...moved.map((stats) => stats.max_speed_mps)) : null,
    points: tagged.length > 0 ? tagged.reduce((sum, actions) => sum + actions.points, 0) : null,
    errors: tagged.length > 0 ? tagged.reduce((sum, actions) => sum + actions.errors, 0) : null,
  }
}
