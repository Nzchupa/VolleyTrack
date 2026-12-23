import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { reviewApi } from '@/lib/api'

interface ReviewCardProps {
  eventId: string
  onReview: () => void
}

/** Says how many rallies the program is not sure about; nothing when there are none. */
export function ReviewCard({ eventId, onReview }: ReviewCardProps) {
  const { t } = useTranslation()
  const review = useQuery({
    queryKey: ['review', eventId],
    queryFn: () => reviewApi.event(eventId),
  })
  const count = review.data?.doubtful.length ?? 0
  if (!review.data || count === 0) {
    return null
  }
  return (
    <div className="flex flex-col items-start gap-3 rounded-lg border border-border bg-card p-3 text-sm sm:flex-row sm:items-center">
      <span className="flex-1">{t('review.card', { count, total: review.data.rallies })}</span>
      <Button size="sm" onClick={onReview}>
        {t('review.start')}
      </Button>
    </div>
  )
}
