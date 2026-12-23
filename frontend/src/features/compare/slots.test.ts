import { expect, it } from 'vitest'

import { firstSlots, MAX_PLAYERS, toggleSlot } from './slots'

it('keeps the colour of a player when others come and go', () => {
  let slots = firstSlots(['a', 'b', 'c'])
  slots = toggleSlot(slots, 'a')
  expect(slots.indexOf('c')).toBe(2)
  slots = toggleSlot(slots, 'd')
  expect(slots).toEqual(['d', 'b', 'c'])
})

it('takes no more players than there are colours', () => {
  const keys = Array.from({ length: 12 }, (_, index) => String(index))
  const slots = firstSlots(keys)
  expect(slots).toHaveLength(MAX_PLAYERS)
  expect(toggleSlot(slots, '11')).toBe(slots)
})
