import { useTranslation } from 'react-i18next'

import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

import { reliability, type Reliability } from './scope'

const MARK: Record<Reliability, string> = {
  good: 'bg-primary',
  fair: 'bg-warning',
  poor: 'bg-destructive',
}

/** How far the numbers of a player can be trusted: time seen against time guessed. */
export function SeenShare({
  visibleS,
  estimatedS,
}: {
  visibleS: number
  estimatedS?: number | null
}) {
  const { t } = useTranslation()
  const mark = reliability(visibleS, estimatedS)
  if (!mark) {
    return <span title={t('players.seenUnknown')}>—</span>
  }
  const word = t(`players.reliability.${mark.level}`)
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap" title={word}>
      <span className={cn('h-2 w-2 shrink-0 rounded-full', MARK[mark.level])} aria-hidden />
      {t('format.percent', { value: formatNumber(mark.seen * 100) })}
      <span className="sr-only">{word}</span>
    </span>
  )
}
