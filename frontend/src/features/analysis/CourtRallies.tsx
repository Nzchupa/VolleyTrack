import { Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { CourtRally } from '@/lib/api'
import { formatClock } from '@/lib/format'
import { cn } from '@/lib/utils'

interface CourtRalliesProps {
  rallies: CourtRally[]
  teamId: string
  onWatch: (videoId: string, time: number) => void
}

/** The rallies behind a plus-minus with the lineup of each, so that it can be checked. */
export function CourtRallies({ rallies, teamId, onWatch }: CourtRalliesProps) {
  const { t } = useTranslation()
  return (
    <ul
      aria-label={t('plusMinus.rallies')}
      className="max-h-96 divide-y divide-border overflow-y-auto rounded-lg border border-border bg-card"
    >
      {rallies.map((rally) => {
        const won = rally.point_team_id === teamId
        const { numbers, full } = rally.lineups[teamId]
        return (
          <li key={rally.id}>
            <button
              type="button"
              onClick={() => onWatch(rally.video_id, rally.t_s)}
              className="flex min-h-11 w-full items-center gap-3 px-3 py-2 text-left text-sm tabular-nums hover:bg-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
            >
              <Play size={14} aria-hidden className="shrink-0 text-muted-foreground" />
              <span className={cn('w-20 shrink-0', won ? 'font-semibold' : 'text-muted-foreground')}>
                {t(won ? 'plusMinus.won' : 'plusMinus.lost')}
              </span>
              <span className="min-w-0">
                <span className="block">
                  {[
                    t('formation.set', { no: rally.set_no }),
                    rally.points_after.join(':'),
                    formatClock(rally.t_s),
                  ].join(' · ')}
                </span>
                <span className="block text-muted-foreground">
                  {t('plusMinus.lineup', { numbers: numbers.join(', ') })}
                  {!full && ` ${t('plusMinus.notFull')}`}
                </span>
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}
