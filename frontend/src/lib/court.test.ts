import { describe, expect, it } from 'vitest'

import { minimapToCanvas } from './court'

describe('minimapToCanvas', () => {
  it('keeps a server behind either end line on the map', () => {
    for (const y_m of [-2, 20]) {
      const { x, y } = minimapToCanvas(8, y_m, 130, 240)
      expect(x).toBeGreaterThan(0)
      expect(x).toBeLessThan(130)
      expect(y).toBeGreaterThan(0)
      expect(y).toBeLessThan(240)
    }
  })
})
