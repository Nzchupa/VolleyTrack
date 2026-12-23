import { describe, expect, it } from 'vitest'

import { remainingS } from './eta'

describe('remainingS', () => {
  it('uses the speed seen since the first sample, also for a resumed job', () => {
    expect(remainingS({ progress: 0.8, atMs: 0 }, { progress: 0.9, atMs: 10_000 })).toBeCloseTo(10)
  })

  it('says nothing before there is enough to measure', () => {
    expect(remainingS({ progress: 0, atMs: 0 }, { progress: 0.5, atMs: 1000 })).toBeNull()
    expect(remainingS({ progress: 0.5, atMs: 0 }, { progress: 0.5, atMs: 60_000 })).toBeNull()
  })
})
