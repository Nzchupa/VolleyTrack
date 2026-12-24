import { describe, expect, it } from 'vitest'

import type { StarterSuggestion } from '@/lib/api'

import type { ResolvedAnchor } from './anchors'
import { matchSuggestions, numberChoices } from './suggestions'

const toCourt = (x_px: number, y_px: number) => ({ x_m: x_px / 100, y_m: y_px / 100 })
const teams = { near: 'ours', far: 'guests' }

function found(x: number, number: number | null, side: 'near' | 'far' = 'near'): StarterSuggestion {
  return { x_px: x, y_px: side === 'near' ? 300 : 1200, side, number, sure: number !== null }
}

function marked(key: string, x: number, number = ''): ResolvedAnchor {
  return {
    key,
    x_px: x,
    y_px: 300,
    team_id: '',
    number,
    libero: false,
    savedZone: null,
    side: 'near',
    zone: null,
    effectiveTeamId: 'ours',
  }
}

describe('matchSuggestions', () => {
  it('offers only players who are not marked and helps with the number of those who are', () => {
    const { open, hints } = matchSuggestions(
      [found(100, 7), found(400, 9), found(700, 12)],
      [marked('a', 130), marked('b', 420, '9')],
      toCourt,
      teams,
    )
    expect(open.map((player) => player.number)).toEqual([12])
    expect(hints).toEqual({ a: 7 })
  })

  it('never offers a number twice in one team, the other team may have it', () => {
    const { open, hints } = matchSuggestions(
      [found(100, 7), found(700, 7), found(700, 7, 'far')],
      [marked('a', 100), marked('b', 400, '7')],
      toCourt,
      teams,
    )
    expect(hints).toEqual({})
    expect(open.map((p) => [p.side, p.number, p.sure])).toEqual([
      ['near', null, false],
      ['far', 7, true],
    ])
  })

  it('leaves a number read without certainty to a look of its own', () => {
    const { hints, sureHints } = matchSuggestions(
      [found(100, 7), { ...found(400, 9), sure: false }],
      [marked('a', 100), marked('b', 400)],
      toCourt,
      teams,
    )
    expect(hints).toEqual({ a: 7, b: 9 })
    expect(sureHints).toEqual({ a: 7 })
  })

  it('gives each found player to the closest click only', () => {
    const { open, hints } = matchSuggestions(
      [found(100, 7)],
      [marked('a', 180), marked('b', 110)],
      toCourt,
      teams,
    )
    expect(open).toEqual([])
    expect(hints).toEqual({ b: 7 })
  })
})

it('numberChoices leaves out numbers already given or just read', () => {
  const { open } = matchSuggestions([found(700, 12)], [], toCourt, teams)
  const choices = numberChoices({ ours: [7, 12, 5, 3] }, 'ours', [marked('a', 100, '7')], open)
  expect(choices).toEqual([5, 3])
  expect(numberChoices({ ours: [7] }, null, [], [])).toEqual([])
})
