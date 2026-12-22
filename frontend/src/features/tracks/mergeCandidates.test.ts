import { describe, expect, it } from 'vitest'

import type { TrackInfo } from '@/lib/api'

import { mergeCandidates } from './mergeCandidates'

function track(track_no: number, from: number, to: number, identity: string | null, hidden = false) {
  return { track_no, frame_from: from, frame_to: to, identity, hidden } as TrackInfo
}

describe('mergeCandidates', () => {
  it('offers the same slot first, then the closest, never overlapping or deleted ones', () => {
    const selected = track(1, 100, 200, 'A1')
    const result = mergeCandidates(selected, [
      selected,
      track(2, 210, 300, 'A2'),
      track(3, 500, 600, 'A1'),
      track(4, 150, 400, 'A1'),
      track(5, 205, 300, 'A1', true),
      track(6, 0, 95, null),
    ])
    expect(result.map((c) => [c.track.track_no, c.gap])).toEqual([
      [3, 300],
      [6, -5],
      [2, 10],
    ])
  })
})
