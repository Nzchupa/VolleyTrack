import { describe, expect, it } from 'vitest'

import type { Video } from '@/lib/api'

import { readiness } from './readiness'

const video = (id: string, status: string) => ({ id, status }) as Video
const match = { kind: 'match', team_a_id: 'a', team_b_id: 'b' }

describe('readiness', () => {
  it('points at the first video that needs each step', () => {
    const steps = readiness({
      event: match,
      videos: [video('1', 'processed'), video('2', 'proxy_ready'), video('3', 'calibrated')],
      numbered: 5,
      rallies: 0,
    })
    const step = (key: string) => steps.find((item) => item.key === key)!
    expect(step('calibration')).toMatchObject({ done: false, open: true, count: [2, 3], videoId: '2' })
    expect(step('processing')).toMatchObject({ done: false, count: [1, 3], videoId: '3' })
    expect(step('numbers')).toMatchObject({ done: false, count: [5, 12], videoId: '1' })
  })

  it('is not held up by a file that cannot be read', () => {
    const steps = readiness({
      event: match,
      videos: [video('1', 'processed'), video('2', 'failed')],
      numbered: 12,
      rallies: 3,
    })
    expect(steps.every((step) => step.done)).toBe(true)
  })

  it('asks a training neither for teams nor for rallies', () => {
    const steps = readiness({
      event: { kind: 'training', team_a_id: null, team_b_id: null },
      videos: [],
      numbered: 0,
      rallies: 0,
    })
    expect(steps.map((step) => step.key)).toEqual(['videos', 'calibration', 'processing', 'numbers'])
    expect(steps.filter((step) => step.open).map((step) => step.key)).toEqual(['videos'])
  })
})
