import { expect, it } from 'vitest'

import type { CourtRally } from '@/lib/api'

import { balance, bestGroups, playersOf } from './plusMinus'

const SIX = [1, 2, 3, 4, 5, 6]
const WITH_7 = [1, 2, 3, 4, 5, 7]

let next = 0
const rally = (winner: string | null, numbers: number[], full = numbers.length === 6) =>
  ({
    id: String(next++),
    point_team_id: winner,
    lineups: { a: { numbers, full }, b: { numbers: [], full: false } },
  }) as unknown as CourtRally
const times = (count: number, make: () => CourtRally) => Array.from({ length: count }, make)

it('counts won and lost rallies with and without a player', () => {
  const rallies = [
    rally('a', SIX),
    rally('a', SIX),
    rally('b', SIX),
    rally('b', WITH_7),
    // Nobody knows who won, and who the sixth was: neither says anything about № 6.
    rally(null, SIX),
    rally('a', [1, 2, 3, 4, 5]),
  ]
  const players = playersOf(rallies, 'a')
  const player = (number: number) => players.find((item) => item.numbers[0] === number)!
  expect(player(6).on).toEqual({ won: 2, lost: 1 })
  expect(player(6).off).toEqual({ won: 0, lost: 1 })
  expect(player(7).off).toEqual({ won: 2, lost: 1 })
  expect(player(1).on).toEqual({ won: 3, lost: 2 })
  expect(player(1).off).toEqual({ won: 0, lost: 0 })
  expect(balance(player(7).on)).toBe(-1)
  expect(playersOf(rallies, 'b')).toEqual([])
})

it('ranks groups by the share of won rallies and leaves out rare ones', () => {
  const rallies = [
    ...times(8, () => rally('a', SIX)),
    ...times(4, () => rally('b', SIX)),
    ...times(5, () => rally('a', WITH_7)),
    ...times(5, () => rally('b', WITH_7)),
    ...times(3, () => rally('a', [1, 2, 3, 4, 7, 8])),
  ]
  expect(bestGroups(rallies, 'a', 6).map((group) => group.numbers)).toEqual([SIX, WITH_7])
})

it('keeps only pairs whose players also played without each other', () => {
  const rallies = [
    ...times(10, () => rally('a', [1, 2, 3, 4, 5, 7])),
    ...times(10, () => rally('b', [1, 2, 3, 4, 6, 7])),
    ...times(10, () => rally('a', [1, 2, 3, 4, 5, 8])),
    ...times(10, () => rally('b', [1, 2, 3, 4, 6, 8])),
  ]
  const pairs = bestGroups(rallies, 'a', 2)
  // № 1–4 never left the court, so a pair with them would say nothing new.
  expect(pairs.map((pair) => pair.numbers.join())).toEqual(['5,7', '5,8', '6,7', '6,8'])
  expect(pairs[0].on).toEqual({ won: 10, lost: 0 })
  expect(bestGroups(rallies, 'a', 3)).toEqual([])
})
