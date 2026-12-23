import type { TFunction } from 'i18next'

/** Rough duration in words, for estimates: "менше хвилини", "12 хв", "1 год 5 хв". */
export function durationText(t: TFunction, seconds: number): string {
  const minutes = Math.round(seconds / 60)
  if (minutes < 1) return t('format.lessThanMinute')
  if (minutes < 60) return t('format.minutes', { minutes })
  return t('format.hours', { hours: Math.floor(minutes / 60), minutes: minutes % 60 })
}
