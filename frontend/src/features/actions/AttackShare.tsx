import { useTranslation } from 'react-i18next'

import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

import { FEW, type AttackSummary } from './attacks'

/** Efficiency of some attacks, muted when there are too few to mean much. */
export function Efficiency({ of }: { of: AttackSummary }) {
  const { t } = useTranslation()
  if (of.efficiency === null) {
    return <span className="text-muted-foreground">—</span>
  }
  return (
    <span className={cn(of.total < FEW ? 'text-muted-foreground' : 'font-semibold')}>
      {t('format.percent', { value: formatNumber(of.efficiency * 100) })}
    </span>
  )
}

/** How many attacks brought the point, with their share below. */
export function Points({ of }: { of: AttackSummary }) {
  const { t } = useTranslation()
  return (
    <>
      {of.points}
      {of.points > 0 && (
        <span className="block whitespace-nowrap text-xs text-muted-foreground">
          {t('format.percent', { value: formatNumber((of.points / of.total) * 100) })}
        </span>
      )}
    </>
  )
}
