import type { TFunction } from 'i18next'

/** Rough duration in words, for estimates: "менше хвилини", "12 хв", "1 год 5 хв". */
export function durationText(t: TFunction, seconds: number): string {
  const minutes = Math.round(seconds / 60)
  if (minutes < 1) return t('format.lessThanMinute')
  if (minutes < 60) return t('format.minutes', { minutes })
  return t('format.hours', { hours: Math.floor(minutes / 60), minutes: minutes % 60 })
}

const LOCALE = 'uk-UA'
const clockDate = new Intl.DateTimeFormat(LOCALE, {
  day: '2-digit',
  month: '2-digit',
  year: 'numeric',
  timeZone: 'UTC',
})

/** A number the Ukrainian way with a fixed count of decimals: 69,0. */
export function formatNumber(value: number, digits = 0): string {
  return new Intl.NumberFormat(LOCALE, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value)
}

/** A whole number with its sign: +5, −3, 0. */
export function formatSigned(value: number): string {
  const size = formatNumber(Math.abs(value))
  return size === '0' ? size : `${value > 0 ? '+' : '−'}${size}`
}

/** An ISO day (2026-12-12) as 12.12.2026. */
export function formatDate(iso: string): string {
  return clockDate.format(new Date(`${iso}T00:00:00Z`))
}

const localMoment = new Intl.DateTimeFormat(LOCALE, { dateStyle: 'medium', timeStyle: 'short' })

/** A UTC timestamp as date and time of this computer: 23 груд. 2026 р., 14:05. */
export function formatDateTime(iso: string): string {
  return localMoment.format(new Date(iso))
}

/** m:ss for a time in seconds, h:mm:ss from an hour on. */
export function formatClock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  const minutes = Math.floor(total / 60)
  const rest = String(total % 60).padStart(2, '0')
  return minutes < 60
    ? `${minutes}:${rest}`
    : `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}:${rest}`
}

const SIZE_UNITS = ['kilobyte', 'megabyte', 'gigabyte'] as const

/** File size with the unit that keeps the number short: 850 кБ, 12,4 МБ, 3,1 ГБ. */
export function formatBytes(bytes: number): string {
  let value = bytes / 1024
  let unit = 0
  while (value >= 1024 && unit < SIZE_UNITS.length - 1) {
    value /= 1024
    unit += 1
  }
  return new Intl.NumberFormat(LOCALE, {
    style: 'unit',
    unit: SIZE_UNITS[unit],
    maximumFractionDigits: 1,
  }).format(value)
}
