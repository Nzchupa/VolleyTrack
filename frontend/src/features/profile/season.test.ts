import { describe, expect, it } from 'vitest'

import type { ProfileEvent } from '@/lib/api'

import { filterEvents, seasonOf, seasonsOf, totals } from './season'

const event = (date: string | null, changes: Partial<ProfileEvent> = {}): ProfileEvent => ({
  event_id: String(date), title: 'Гра', date, kind: 'match', opponent: null, stats: null, outdated: false, actions: null, ...changes,
})
const stats = (visible_s: number, distance_m: number, max_speed_mps: number) =>
  ({ visible_s, distance_m, max_speed_mps }) as ProfileEvent['stats']

describe('season', () => {
  it('changes in August', () => {
    expect(seasonOf('2026-07-31')).toBe('2025/26')
    expect(seasonOf('2026-08-01')).toBe('2026/27')
    expect(seasonOf('1999-09-01')).toBe('1999/00')
    expect(seasonOf(null)).toBeNull()
    const events = [event('2025-10-01'), event(null), event('2026-10-01'), event('2026-12-01', { kind: 'training' })]
    expect(seasonsOf(events)).toEqual(['2026/27', '2025/26'])
    expect(filterEvents(events, { season: '2026/27', kind: 'match' })).toHaveLength(1)
    expect(filterEvents(events, { season: '', kind: '' })).toHaveLength(4)
  })

  it('weighs events by time and leaves old calculations out of the movement', () => {
    const sum = totals([
      event('2026-10-01', { stats: stats(600, 200, 4) }),
      event('2026-10-02', { stats: stats(1200, 1000, 5), actions: { points: 3, errors: 1 } as never }),
      event('2026-10-03', { stats: stats(600, 9000, 12), outdated: true, actions: { points: 2, errors: 0 } as never }),
    ])
    expect(sum).toEqual({ events: 3, visibleS: 1800, distancePerMin: 40, maxSpeedMps: 5, points: 5, errors: 1 })
    expect(totals([event('2026-10-01')])).toMatchObject({ distancePerMin: null, maxSpeedMps: null, points: null })
  })
})
