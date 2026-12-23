import { describe, expect, it } from 'vitest'

import { playSpans, skipFrom, spansLength } from './rallySpans'

const rally = (frame_start: number, frame_end: number) => ({ frame_start, frame_end })

describe('rally spans', () => {
  // 10 fps: rallies at 20–30 s, 0.5–5 s and 32–40 s.
  const spans = playSpans([rally(200, 300), rally(5, 50), rally(320, 400)], 10)

  it('adds air, sorts, and joins rallies without a pause between them', () => {
    expect(spans).toEqual([
      { start: 0, end: 7 },
      { start: 19, end: 42 },
    ])
    expect(spansLength(spans, 41)).toBe(29)
  })

  it('jumps over pauses only', () => {
    expect(skipFrom(spans, 3)).toBeNull()
    expect(skipFrom(spans, 7)).toBe(19)
    expect(skipFrom(spans, 19)).toBeNull()
    expect(skipFrom(spans, 42)).toBe('end')
    expect(skipFrom([], 0)).toBe('end')
  })
})
