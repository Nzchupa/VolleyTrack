import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'

import { CourtDiagram } from './CourtDiagram'

const MIN_POINTS = 4
const CHECKED_POINTS = 6

interface CalibrationGuideProps {
  placed: Set<string>
  /** The point asked for now. */
  selected: string | null
  /** The point asked for already has a place and is being moved. */
  correcting: boolean
  onSkip: () => void
}

/** Says above the frame what to click next, one point at a time (SPEC §9.3). */
export function CalibrationGuide({ placed, selected, correcting, onSkip }: CalibrationGuideProps) {
  const { t } = useTranslation()
  const count = placed.size
  return (
    <div className="mb-3 space-y-2 rounded-lg border border-border bg-card p-4">
      {count === 0 && (
        <p className="text-sm text-muted-foreground">{t('calibration.intro')}</p>
      )}
      <div aria-live="polite" className="space-y-1">
        <p className="text-lg font-semibold">
          {selected
            ? t('calibration.guide.now', { point: t(`calibration.points.${selected}`) })
            : t(count >= CHECKED_POINTS ? 'calibration.guide.done' : 'calibration.guide.pick')}
        </p>
        {count >= MIN_POINTS && count < CHECKED_POINTS && (
          <p className="text-sm">
            {t('calibration.guide.enough', { count: CHECKED_POINTS - count })}
          </p>
        )}
        {selected && count >= CHECKED_POINTS && (
          <p className="text-sm">{t('calibration.guide.optional')}</p>
        )}
      </div>
      {selected && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {/* The large diagram stands beside the frame only where there is room.
              DE: Das große Schema steht nur bei genug Platz neben dem Bild. */}
          <div className="w-16 shrink-0 lg:hidden">
            <CourtDiagram placedNames={placed} selectedName={selected} />
          </div>
          <p className="min-w-0 flex-1 basis-48 text-sm text-muted-foreground">
            {t('calibration.guide.same')} {t('calibration.guide.moment')}
          </p>
          {!correcting && (
            <Button size="sm" variant="outline" onClick={onSkip}>
              {t('calibration.guide.skip')}
            </Button>
          )}
        </div>
      )}
    </div>
  )
}
