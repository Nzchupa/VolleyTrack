import { describe, expect, it } from 'vitest'

import { boxesAt, frameAt, indexOverlay, SKELETON_EDGES, skeletonSegments } from './overlayFrames'

describe('overlayFrames', () => {
  const index = indexOverlay({
    fps: 30,
    frames: [
      [10, [['1', 0, 0, 10, 10, 0]]],
      [11, [['1', 1, 0, 11, 10, 1]]],
      [20, [['2', 5, 5, 15, 15, 0]]],
    ],
    tracks: {},
  })

  it('maps media time to the frame on screen (floor, not round)', () => {
    expect(frameAt(10 / 30, 30)).toBe(10)
    expect(frameAt(10.6 / 30, 30)).toBe(10)
    expect(frameAt(10.5 / 30, 30)).toBe(10)
  })

  it('returns the exact frame when present', () => {
    expect(boxesAt(index, 11)[0][1]).toBe(1)
  })

  it('holds the previous boxes for a couple of missing frames only', () => {
    expect(boxesAt(index, 12)[0][1]).toBe(1)
    expect(boxesAt(index, 13)[0][1]).toBe(1)
    expect(boxesAt(index, 14)).toEqual([])
  })

  it('is empty without data', () => {
    expect(boxesAt(indexOverlay(undefined), 0)).toEqual([])
  })
})

describe('skeletonSegments', () => {
  it('draws only bones with both ends visible', () => {
    const kp = Array.from({ length: 34 }, (_, i) => i)
    kp[2 * 7] = -1 // left elbow hidden
    kp[2 * 7 + 1] = -1
    const segments = skeletonSegments(kp)
    expect(segments).toHaveLength(SKELETON_EDGES.length - 2) // shoulder–elbow, elbow–wrist
    expect(segments[0]).toEqual([10, 11, 12, 13]) // shoulders 5–6
  })

  it('is empty without keypoints', () => {
    expect(skeletonSegments(null)).toEqual([])
    expect(skeletonSegments(undefined)).toEqual([])
  })
})
