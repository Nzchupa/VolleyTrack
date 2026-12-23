import { RotateCcw } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'

interface ErrorStateProps {
  error: Error
  onRetry?: () => void
}

/**
 * Data could not be loaded. Shown instead of the empty state, which would claim that
 * there is no data.
 * DE: Daten konnten nicht geladen werden; statt des Leerzustands, der „keine Daten“ hieße.
 */
export function ErrorState({ error, onRetry }: ErrorStateProps) {
  const { t } = useTranslation()
  return (
    <div
      role="alert"
      className="mt-4 flex flex-col items-start gap-3 rounded-lg border border-destructive p-4 text-sm"
    >
      <div className="min-w-0 break-words">
        <p className="font-medium">{t('common.loadFailed')}</p>
        <p className="mt-1 text-muted-foreground">{error.message}</p>
      </div>
      {onRetry && (
        <Button size="sm" variant="outline" onClick={onRetry}>
          <RotateCcw size={14} />
          {t('common.retry')}
        </Button>
      )}
    </div>
  )
}
