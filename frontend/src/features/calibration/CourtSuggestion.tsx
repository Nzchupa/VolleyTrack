import { LoaderCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'

export type SuggestionState = 'searching' | 'found' | 'missing' | 'missingHints' | 'failed'

interface CourtSuggestionProps {
  state: SuggestionState
  /** Too little paint in the distance to measure there (four points only). */
  rough: boolean
  saving: boolean
  onAccept: () => void
  onReject: () => void
}

/** The court the program found by itself: only a proposal until the user agrees (SPEC §9.3). */
export function CourtSuggestion({ state, rough, saving, onAccept, onReject }: CourtSuggestionProps) {
  const { t } = useTranslation()
  if (state === 'searching') {
    return (
      <div
        role="status"
        className="mb-3 flex items-center gap-3 rounded-lg border border-border bg-card p-4"
      >
        <LoaderCircle className="shrink-0 animate-spin motion-reduce:animate-none" aria-hidden />
        <p className="text-sm">{t('calibration.findCourt.searching')}</p>
      </div>
    )
  }
  if (state !== 'found') {
    return (
      <p role="status" className="mb-3 rounded-lg border border-border bg-card p-4 text-sm">
        {t(`calibration.findCourt.${state}`)}
      </p>
    )
  }
  return (
    <div role="status" className="mb-3 space-y-3 rounded-lg border border-primary bg-card p-4">
      <p className="text-lg font-semibold">{t('calibration.findCourt.found')}</p>
      <p className="text-sm">{t('calibration.findCourt.check')}</p>
      {rough && <p className="text-sm font-medium">{t('calibration.findCourt.rough')}</p>}
      <div className="flex flex-wrap gap-2">
        <Button onClick={onAccept} disabled={saving}>
          {t('calibration.findCourt.accept')}
        </Button>
        <Button variant="outline" onClick={onReject}>
          {t('calibration.findCourt.reject')}
        </Button>
      </div>
      <p className="text-sm text-muted-foreground">{t('calibration.findCourt.correct')}</p>
    </div>
  )
}
