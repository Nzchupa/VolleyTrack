import { useTranslation } from 'react-i18next'

import type { Team } from '@/lib/api'
import { cn } from '@/lib/utils'

import { useRallyUpdate } from './useRallyUpdate'

interface PointButtonsProps {
  rallyId: string
  pointTeamId: string | null
  teams: (Team | undefined)[]
  size?: 'sm' | 'md'
}

/** One click sets who won the rally; clicking the chosen team again clears it. */
export function PointButtons({ rallyId, pointTeamId, teams, size = 'md' }: PointButtonsProps) {
  const { t } = useTranslation()
  const update = useRallyUpdate()
  return (
    <div className="flex min-w-0 flex-1 gap-1" role="group" aria-label={t('score.pointWonBy')}>
      {teams.map((team) =>
        team ? (
          <button
            key={team.id}
            type="button"
            aria-pressed={pointTeamId === team.id}
            disabled={update.isPending}
            onClick={(event) => {
              event.stopPropagation()
              update.mutate({
                id: rallyId,
                data: { point_team_id: pointTeamId === team.id ? null : team.id },
              })
            }}
            className={cn(
              'flex min-w-0 flex-1 items-center justify-center gap-1 rounded-md border border-border px-2 font-medium transition-colors',
              size === 'sm' ? 'h-11 text-xs lg:h-7' : 'h-11 text-sm lg:h-9',
              pointTeamId === team.id
                ? 'border-primary bg-primary text-primary-foreground'
                : 'bg-secondary hover:bg-accent',
            )}
            title={t('score.pointFor', { team: team.name })}
          >
            {/* Team colours are the owner's data (team library), not UI styling. */}
            <span
              className="h-2.5 w-2.5 shrink-0 rounded-full border border-border"
              style={{ backgroundColor: team.color_primary }}
            />
            <span className="truncate">{team.name}</span>
          </button>
        ) : null,
      )}
    </div>
  )
}
