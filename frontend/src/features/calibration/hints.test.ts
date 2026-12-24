import { describe, expect, it } from 'vitest'

import { canSearchFrom } from './hints'

describe('canSearchFrom', () => {
  it('needs both ends of one line across the court', () => {
    expect(canSearchFrom([])).toBe(false)
    expect(canSearchFrom(['corner_bl', 'corner_tl'])).toBe(false)
    expect(canSearchFrom(['corner_bl', 'attack_br', 'corner_br'])).toBe(true)
  })
})
