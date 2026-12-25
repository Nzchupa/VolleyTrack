import { describe, expect, it } from 'vitest'

import type { ScorePlace, SetCheck } from '@/lib/api'

import { listPlaces, pointsOff, readScore } from './scoreCheck'

const place = (id: string) => ({ id }) as ScorePlace
const set = (more: Partial<SetCheck>): SetCheck => ({
  set_no: 1,
  real: [25, 20],
  counted: [25, 20],
  missing: [0, 0],
  surplus: [0, 0],
  places: [],
  ...more,
})

describe('readScore', () => {
  it('drops empty rows at the end only', () => {
    expect(readScore([['25', '21'], [' 20', '25 '], ['', '']])).toEqual([[25, 21], [20, 25]])
    expect(readScore([['', '']])).toEqual([])
    expect(readScore([['', ''], ['25', '21']])).toBeNull()
    expect(readScore([['25', '']])).toBeNull()
  })
})

describe('places', () => {
  it('counts points off in both directions', () => {
    expect(pointsOff([set({ missing: [2, 0] }), set({ missing: [1, 0], surplus: [0, 1] })])).toBe(4)
  })

  it('keeps the unlikely ones back and leaves out the skipped', () => {
    const places = ['a', 'b', 'c', 'd', 'e'].map(place)
    const { first, rest } = listPlaces([set({ missing: [1, 0], places })], ['b'])
    expect(first.map((item) => item.place.id)).toEqual(['a', 'c', 'd'])
    expect(rest.map((item) => item.place.id)).toEqual(['e'])
  })
})
