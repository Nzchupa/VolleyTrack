import { fireEvent, render, screen, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { shotsApi, type Shot, type Team } from '@/lib/api'

import { bySituation, mostOf, pairsOf } from './attacks'
import { AttackView } from './AttackView'

const shot = (number: number | null, rest: Partial<Shot> = {}) =>
  ({
    id: `${number}-${JSON.stringify(rest)}`,
    team_id: 'a',
    number,
    kind: 'attack',
    result: 'point',
    zone: null,
    from: null,
    phase: 'reception',
    pass_quality: 3,
    setter: null,
    source: 'manual',
    ...rest,
  }) as Shot
const SHOTS = [
  shot(7),
  shot(7, { result: 'blocked', pass_quality: 1 }),
  shot(7, { result: 'error', phase: 'counter', pass_quality: null }),
  shot(7, { result: 'error', phase: null, pass_quality: null }),
]

it('splits attacks by how they came about', () => {
  const { reception, goodPass, badPass, counter } = bySituation(SHOTS)
  expect([reception, goodPass, badPass, counter].map((part) => part.efficiency)).toEqual([
    0, 1, -1, -1,
  ])
  expect(bySituation([]).counter.efficiency).toBeNull()
})

it('puts setter and attacker together, unknown numbers on their own', () => {
  const pairs = pairsOf([
    shot(9, { setter: { number: null } }),
    shot(7, { setter: { number: 1 } }),
    shot(7, { setter: { number: 1 }, result: 'played' }),
    shot(7),
  ])
  expect(pairs.map(({ setter, attacker, total }) => [setter, attacker, total])).toEqual([
    [1, 7, 2],
    [null, 9, 1],
  ])
})

it('names no favourite when two share the first place', () => {
  expect(mostOf([1, 2, 1, null])).toEqual({ value: 1, count: 2, of: 3 })
  expect(mostOf([1, 2])).toBeNull()
  expect(mostOf([null])).toBeNull()
})

it('shows the efficiency per player and opens them', async () => {
  vi.spyOn(shotsApi, 'event').mockResolvedValue({
    event_id: 'e',
    shots: SHOTS,
    receptions: [],
    target: { x_m: 6, y_m: 8, perfect_m: 2, good_m: 3.5 },
  })
  const onShowPlayer = vi.fn()
  render(
    <Providers>
      <AttackView
        eventId="e"
        part=""
        teams={[{ id: 'a', name: 'Наші', color_primary: '#ff0000' }] as Team[]}
        onShowPlayer={onShowPlayer}
      />
    </Providers>,
  )
  const player = await screen.findByRole('button', { name: '№7' })
  // One point, one block and two errors out of four.
  expect(within(player.closest('tr')!).getByText(/^[-−]50 %$/)).toBeInTheDocument()
  fireEvent.click(player)
  expect(onShowPlayer).toHaveBeenCalledWith('player:a:7')
})
