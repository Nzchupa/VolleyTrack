import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { scoreCheckApi } from '@/lib/api'

import { pointsOff } from './scoreCheck'

interface ScoreCheckCardProps {
  eventId: string
  onOpen: () => void
}

/** Invites to compare with the real score, or says how the comparison stands. */
export function ScoreCheckCard({ eventId, onOpen }: ScoreCheckCardProps) {
  const { t } = useTranslation()
  const check = useQuery({
    queryKey: ['score-check', eventId],
    queryFn: () => scoreCheckApi.event(eventId),
  })
  if (!check.data || check.data.needs_teams || check.data.rallies === 0) {
    return null
  }
  const off = pointsOff(check.data.sets)
  let text = t('scoreCheck.card')
  if (check.data.real.length > 0) {
    text = off > 0 ? t('scoreCheck.cardDiffers', { count: off }) : t('scoreCheck.cardAgrees')
  }
  return (
    <div className="flex flex-col items-start gap-3 rounded-lg border border-border bg-card p-3 text-sm sm:flex-row sm:items-center">
      <span className="flex-1">{text}</span>
      <Button size="sm" variant="outline" onClick={onOpen}>
        {t('scoreCheck.open')}
      </Button>
    </div>
  )
}
