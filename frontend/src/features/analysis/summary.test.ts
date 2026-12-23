import { expect, it } from 'vitest'

import type { PlayerActions, PlayerStats, RallyScore } from '@/lib/api'

import { leaders, leadSteps, ralliesIn, teamSummary } from './summary'

const rally = (set_no: number, server: string | null, winner: string | null, after: number[]) =>
  ({
    id: `${set_no}-${after.join('-')}`,
    set_no,
    serving_team_id: server,
    point_team_id: winner,
    points_after: after,
  }) as RallyScore
const rallies = [
  rally(1, 'a', 'a', [1, 0]),
  rally(1, 'a', 'b', [1, 1]),
  rally(1, 'b', 'b', [1, 2]),
  rally(1, 'b', null, [1, 2]),
  rally(2, null, 'a', [1, 0]),
]
const player = (team_id: string | null, number: number | null, rest: Partial<PlayerStats>) =>
  ({
    team_id,
    number,
    visible_s: 100,
    estimated_s: 0,
    distance_m: 0,
    max_speed_mps: 0,
    ...rest,
  }) as PlayerStats
const tags = (team_id: string, number: number | null, rest: Partial<PlayerActions>) =>
  ({
    team_id,
    number,
    serves: 0,
    aces: 0,
    receptions: 0,
    attacks: 0,
    attack_points: 0,
    blocks: 0,
    block_points: 0,
    errors: 0,
    points: 0,
    ...rest,
  }) as PlayerActions

it('counts serve and reception only where winner and server are known', () => {
  const a = teamSummary(
    'a',
    rallies,
    [tags('a', 1, { aces: 2 }), tags('b', 1, { aces: 5 })],
    [
      player('a', 1, { distance_m: 10, max_speed_mps: 3 }),
      player('a', null, { distance_m: 5, max_speed_mps: 4 }),
      player('b', 1, { distance_m: 99, max_speed_mps: 9 }),
    ],
  )
  expect(a).toMatchObject({
    points: 2,
    serve: { won: 1, of: 2 },
    receive: { won: 0, of: 1 },
    aces: 2,
    distanceM: 15,
    maxSpeedMps: 4,
  })
})

it('follows the lead inside one set, without rallies nobody won', () => {
  expect(leadSteps(rallies, 1).map((step) => step.lead)).toEqual([1, 0, -1])
  expect(ralliesIn(rallies, { set_no: 2 })).toHaveLength(1)
})

it('names the best player, ties too, but never one whose path was mostly guessed', () => {
  const best = leaders(
    [
      player('a', 1, { distance_m: 900, estimated_s: 50 }),
      player('a', 2, { distance_m: 500 }),
      player('a', null, { distance_m: 700 }),
    ],
    [tags('a', 7, { points: 3 }), tags('a', 9, { points: 3 }), tags('a', null, { points: 8 })],
  )
  expect(best.distance).toMatchObject({ number: 2, value: 500 })
  expect(best.points).toEqual({ teamId: 'a', number: 7, value: 3, tied: [9] })
  expect(best.attacks).toBeNull()
})
