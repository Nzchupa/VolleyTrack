import { Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { Measured, PlayerMeasures } from '@/lib/api'
import { formatClock, formatNumber } from '@/lib/format'

// Enough to look at the best ones; the count says how many there are.
const SHOWN = 3
// The run-up belongs to the jump and the toss to the serve.
// DE: Der Anlauf gehört zum Sprung und der Aufwurf zum Aufschlag.
const BEFORE_S = 1.5

interface MeasuresSectionProps {
  measures: PlayerMeasures
  onWatch: (videoId: string, time: number) => void
}

/** Jump heights and serve speeds of one player: always marked as estimates. */
export function MeasuresSection({ measures, onWatch }: MeasuresSectionProps) {
  const { t } = useTranslation()
  const cm = (value: number) => t('format.centimetres', { value: formatNumber(value * 100) })
  const kmh = (value: number) => t('format.kmh', { value: formatNumber(value * 3.6) })
  const kinds: [string, string, Measured | null, (value: number) => string][] = [
    ['jump', 'ofJumps', measures.jumps, cm],
    ['serve', 'ofServes', measures.serves, kmh],
  ]
  return (
    <div className="space-y-3 border-t border-border pt-3">
      <h3 className="text-sm font-semibold">
        {t('players.measures.title')}{' '}
        <span className="rounded bg-secondary px-1.5 py-0.5 text-xs font-normal text-muted-foreground">
          {t('players.measures.estimate')}
        </span>
      </h3>
      {kinds.map(
        ([kind, summary, measured, text]) =>
          measured && (
            <div key={kind}>
              <p className="text-xs text-muted-foreground">{t(`players.measures.${kind}`)}</p>
              <p className="tabular-nums">
                <span className="font-display text-xl font-semibold">
                  {t('players.measures.value', { value: text(measured.moments[0].value) })}
                </span>{' '}
                <span className="text-sm text-muted-foreground">
                  {t('players.measures.error', { error: text(measured.moments[0].error) })}
                </span>
              </p>
              <p className="text-xs text-muted-foreground">
                {t(`players.measures.${summary}`, {
                  count: measured.count,
                  average: text(measured.average),
                })}
              </p>
              <div className="mt-2 flex flex-wrap gap-2">
                {measured.moments.slice(0, SHOWN).map((moment) => {
                  const time = Math.max(0, moment.t_s - BEFORE_S)
                  return (
                    <button
                      key={`${moment.video_id}:${moment.t_s}`}
                      type="button"
                      aria-label={t('players.measures.watch', {
                        value: text(moment.value),
                        time: formatClock(time),
                      })}
                      onClick={() => onWatch(moment.video_id, time)}
                      className="inline-flex min-h-11 items-center gap-1.5 rounded-md border border-border px-2.5 text-sm tabular-nums hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-9"
                    >
                      <Play size={14} aria-hidden />
                      {text(moment.value)}
                    </button>
                  )
                })}
              </div>
            </div>
          ),
      )}
      <p className="text-xs text-muted-foreground">{t('players.measures.note')}</p>
    </div>
  )
}
