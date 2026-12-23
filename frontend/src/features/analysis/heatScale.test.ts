import { describe, expect, it } from 'vitest'

import { heatColor } from './heatScale'

const STOPS = ['#14532D', '#22C55E', '#FDE047', '#F97316']

describe('heatColor', () => {
  it('is transparent at zero and faint for places a player only passed', () => {
    expect(heatColor(0, STOPS)[3]).toBe(0)
    expect(heatColor(0.02, STOPS)[3]).toBeLessThan(30)
  })

  it('goes through the design scale up to the last stop', () => {
    expect(heatColor(0.25, STOPS).slice(0, 3)).toEqual([0x14, 0x53, 0x2d])
    expect(heatColor(0.5, STOPS).slice(0, 3)).toEqual([0x22, 0xc5, 0x5e])
    expect(heatColor(1, STOPS).slice(0, 3)).toEqual([0xf9, 0x73, 0x16])
  })
})
