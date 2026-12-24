import { Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { Team } from '@/lib/api'

import type { PointRun } from './runs'

/** The longest ones are what a coach looks at; the rest is in the chart above. */
const SHOWN = 6

interface RunsListProps {
  runs: PointRun[]
  teams: [Team, Team]
  colors: [string, string]
  onWatch: (videoId: string, time: number) => void
}

/** Points in a row, longest first; a row plays the run from its first rally. */
export function RunsList({ runs, teams, colors, onWatch }: RunsListProps) {
  const { t } = useTranslation()
  return (
    <ul className="divide-y divide-border rounded-lg border border-border bg-card">
      {runs.slice(0, SHOWN).map(({ teamId, points, first, last, server }) => {
        const index = teams[0].id === teamId ? 0 : 1
        return (
          <li key={first.id}>
            <button
              type="button"
              onClick={() => onWatch(first.video_id, first.frame_start / first.fps)}
              className="flex min-h-11 w-full items-center gap-3 px-3 py-2 text-left text-sm hover:bg-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
            >
              <Play size={14} aria-hidden className="shrink-0 text-muted-foreground" />
              <span className="w-8 shrink-0 text-right font-display text-2xl font-semibold tabular-nums">
                {points}
              </span>
              <span className="min-w-0">
                <span className="flex items-center gap-2 font-medium">
                  <span
                    aria-hidden
                    className="h-2 w-2 shrink-0 rounded-full"
                    style={{ backgroundColor: colors[index] }}
                  />
                  <span className="min-w-0 break-words">{teams[index].name}</span>
                </span>
                <span className="block text-muted-foreground tabular-nums">
                  {[
                    last.set_no && t('formation.set', { no: last.set_no }),
                    first.points_before &&
                      last.points_after &&
                      `${first.points_before.join(':')} → ${last.points_after.join(':')}`,
                    server !== null && t('runs.server', { number: server }),
                  ]
                    .filter(Boolean)
                    .join(' · ')}
                </span>
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}
