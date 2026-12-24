import { expect, it } from 'vitest'

import type { RallyScore } from '@/lib/api'

import { pointRuns } from './runs'

let id = 0
const rally = (winner: string | null, rest: Partial<RallyScore> = {}) =>
  ({
    id: String((id += 1)),
    set_no: 1,
    point_team_id: winner,
    point_source: 'auto',
    serving_team_id: null,
    server_number: null,
    ...rest,
  }) as RallyScore

it('finds points in a row, longest first, and who served them', () => {
  const served = { serving_team_id: 'b', server_number: 7 }
  const runs = pointRuns([
    ...['a', 'a', 'a'].map((team) => rally(team)),
    // The first point is won on the serve of the other team.
    rally('b', { serving_team_id: 'a', server_number: 3 }),
    ...['b', 'b', 'b'].map((team) => rally(team, served)),
    rally('a'),
  ])
  expect(runs.map(({ teamId, points, server }) => [teamId, points, server])).toEqual([
    ['b', 4, 7],
    ['a', 3, null],
  ])
})

it('ends a run with the set and with an unknown winner, not with a replay', () => {
  const lengths = (...rallies: RallyScore[]) => pointRuns(rallies).map((run) => run.points)
  expect(lengths(rally('a'), rally('a'), rally(null), rally('a'))).toEqual([])
  expect(
    lengths(rally('a'), rally('a'), rally(null, { point_source: 'manual' }), rally('a')),
  ).toEqual([3])
  expect(lengths(rally('a'), rally('a'), rally('a', { set_no: 2 }))).toEqual([])
})
