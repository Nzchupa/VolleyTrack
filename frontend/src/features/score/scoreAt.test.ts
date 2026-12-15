import { describe, expect, it } from 'vitest'

import type { RallyScore } from '@/lib/api'

import { scoreAt } from './scoreAt'

function rally(id: string, video_id: string, start: number, extra: Partial<RallyScore>): RallyScore {
  return {
    id,
    video_id,
    video: `${video_id}.mp4`,
    fps: 25,
    frame_start: start,
    frame_end: start + 100,
    source: 'auto',
    point_team_id: null,
    point_source: null,
    set_start: null,
    set_no: 1,
    serving_team_id: null,
    serving_source: null,
    ...extra,
  }
}

const rallies: RallyScore[] = [
  rally('r1', 'v1', 100, {
    points_before: [0, 0],
    points_after: [1, 0],
    sets_before: [0, 0],
    sets_after: [0, 0],
    point_team_id: 'A',
    serving_team_id: 'B',
    server_number: 9,
  }),
  rally('r2', 'v2', 50, {
    points_before: [1, 0],
    points_after: [1, 1],
    sets_before: [0, 0],
    sets_after: [0, 0],
    point_team_id: 'B',
    serving_team_id: 'A',
  }),
]
const order = ['v1', 'v2']

describe('scoreAt', () => {
  it('starts at 0:0 before any rally', () => {
    const state = scoreAt(rallies, 'v1', 10, order)
    expect(state.points).toEqual([0, 0])
    expect(state.rally).toBeNull()
  })

  it('shows the score before the rally while it is played', () => {
    const state = scoreAt(rallies, 'v1', 150, order)
    expect(state.live).toBe(true)
    expect(state.points).toEqual([0, 0])
    expect(state.servingTeamId).toBe('B')
    expect(state.serverNumber).toBe(9)
    expect(state.rallyNo).toBe(1)
  })

  it('shows the score after the rally and the winner serves next', () => {
    const state = scoreAt(rallies, 'v1', 500, order)
    expect(state.live).toBe(false)
    expect(state.points).toEqual([1, 0])
    expect(state.servingTeamId).toBe('A')
  })

  it('carries the score over from earlier videos', () => {
    const state = scoreAt(rallies, 'v2', 10, order)
    expect(state.points).toEqual([1, 0])
    expect(state.rally).toBeNull()
    expect(scoreAt(rallies, 'v2', 60, order).rallyNo).toBe(2)
  })
})
