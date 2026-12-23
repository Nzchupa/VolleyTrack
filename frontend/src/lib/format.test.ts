import { expect, it } from 'vitest'

import { formatBytes, formatClock, formatDate, formatNumber } from './format'

it('writes dates, numbers, times and sizes the Ukrainian way', () => {
  expect(formatDate('2026-12-03')).toBe('03.12.2026')
  expect(formatNumber(69, 1)).toBe('69,0')
  expect(formatClock(3725)).toBe('1:02:05')
  const plain = (bytes: number) => formatBytes(bytes).replace(/\s/g, ' ')
  expect(plain(12.4 * 1024 ** 2)).toBe('12,4 МБ')
  expect(plain(3.1 * 1024 ** 3)).toBe('3,1 ГБ')
})
