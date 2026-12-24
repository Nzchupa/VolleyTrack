import { expect, it } from 'vitest'

import { COURT_POINTS } from '@/lib/court'

import { nextPoint } from './nextPoint'

const names = COURT_POINTS.map((point) => point.name)

it('asks for the points in order and comes back to skipped ones', () => {
  expect(nextPoint([], null)).toBe(names[0])
  expect(nextPoint([names[0]], names[0])).toBe(names[1])
  // The last one is placed, the second was skipped.
  const placed = names.filter((name) => name !== names[1])
  expect(nextPoint(placed, names.at(-1)!)).toBe(names[1])
  expect(nextPoint(names, names.at(-1)!)).toBeNull()
})

it('does not ask again for the only point left when it is skipped', () => {
  expect(nextPoint(names.slice(1), names[0])).toBeNull()
})
