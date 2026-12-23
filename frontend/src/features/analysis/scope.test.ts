import { expect, it } from 'vitest'

import { parseScope, reliability } from './scope'

it('reads the part of an event from the address', () => {
  expect(parseScope('')).toEqual({})
  expect(parseScope('set:2')).toEqual({ set_no: 2 })
  expect(parseScope('rally:ab-1')).toEqual({ rally_id: 'ab-1' })
  expect(parseScope('set:x')).toEqual({})
})

it('grades how much of the time was seen', () => {
  expect(reliability(100, 5)?.level).toBe('good')
  expect(reliability(100, 20)?.level).toBe('fair')
  expect(reliability(100, 50)).toEqual({ seen: 0.5, level: 'poor' })
  expect(reliability(100, null)).toBeNull()
})
