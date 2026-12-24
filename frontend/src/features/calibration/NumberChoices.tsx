import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'

/** Numbers the team has played with before, one click each. */
export function NumberChoices({
  numbers,
  onPick,
}: {
  numbers: number[]
  onPick: (number: number) => void
}) {
  const { t } = useTranslation()
  if (numbers.length === 0) return null
  return (
    <span
      role="group"
      aria-label={t('calibration.suggest.earlier')}
      className="flex flex-wrap items-center gap-1"
    >
      <span className="text-xs text-muted-foreground">{t('calibration.suggest.earlier')}</span>
      {numbers.map((number) => (
        <Button
          key={number}
          size="sm"
          variant="outline"
          className="min-w-11 px-2 tabular-nums lg:min-w-9"
          aria-label={t('calibration.suggest.pick', { number })}
          onClick={() => onPick(number)}
        >
          {number}
        </Button>
      ))}
    </span>
  )
}
