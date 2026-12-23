import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Select } from '@/components/ui/select'
import { eventsApi, scoreApi, teamsApi, videosApi, type Team } from '@/lib/api'
import { cn } from '@/lib/utils'

import { PointButtons } from './PointButtons'
import { scoreAt } from './scoreAt'
import { useRallyUpdate } from './useRallyUpdate'

interface ScoreBoardProps {
  eventId: string
  videoId: string
  fps: number
  currentTime: number
}

/**
 * Volleyball scoreboard next to the court map, synced to the video time (SPEC §5.8a, §9.2).
 * DE: Anzeigetafel neben der Feldkarte, synchron zur Videozeit.
 */
export function ScoreBoard({ eventId, videoId, fps, currentTime }: ScoreBoardProps) {
  const { t } = useTranslation()
  const update = useRallyUpdate()
  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const event = useQuery({ queryKey: ['event', eventId], queryFn: () => eventsApi.get(eventId) })
  const videos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

  if (!score.data || !event.data) {
    return null
  }
  const byId = new Map((teams.data ?? []).map((team) => [team.id, team]))
  const teamA = byId.get(score.data.team_a_id ?? '')
  const teamB = byId.get(score.data.team_b_id ?? '')

  if (score.data.needs_teams || !teamA || !teamB) {
    return (
      <section className="rounded-lg border border-border bg-card p-3 text-sm text-muted-foreground">
        <h3 className="mb-1 font-semibold text-foreground">{t('score.title')}</h3>
        {t('score.needsTeams')}
      </section>
    )
  }

  const order = [...(videos.data ?? [])]
    .sort((a, b) => a.order_index - b.order_index)
    .map((video) => video.id)
  const state = scoreAt(score.data.rallies, videoId, Math.round(currentTime * fps), order)
  const rally = state.rally

  const row = (team: Team, index: 0 | 1) => (
    <div className="flex items-center gap-2">
      {/* Team colours are the owner's data (team library), not UI styling. */}
      <span
        className="h-3 w-3 shrink-0 rounded-full border border-border"
        style={{ backgroundColor: team.color_primary }}
      />
      <span className="min-w-0 flex-1 truncate text-sm">{team.name}</span>
      <span
        className={cn(
          'h-2 w-2 shrink-0 rounded-full',
          state.servingTeamId === team.id ? 'bg-primary' : 'bg-transparent',
        )}
        title={state.servingTeamId === team.id ? t('score.serving') : undefined}
        aria-label={state.servingTeamId === team.id ? t('score.serving') : undefined}
      />
      <span
        className="w-5 text-center text-xs tabular-nums text-muted-foreground"
        title={t('score.setsWon')}
      >
        {state.sets[index]}
      </span>
      <span className="w-8 text-right font-display text-3xl font-bold tabular-nums">{state.points[index]}</span>
    </div>
  )

  const setMode = rally?.set_start == null ? 'auto' : rally.set_start ? 'new' : 'continue'
  const servingMode = rally?.serving_source === 'manual' ? (rally.serving_team_id ?? '') : 'auto'

  return (
    <section className="space-y-3 rounded-lg border border-border bg-card p-3" aria-live="polite">
      <div className="flex items-center justify-between text-xs text-muted-foreground">
        <span className="font-semibold text-foreground">{t('score.title')}</span>
        <span>{t('score.set', { no: state.setNo })}</span>
      </div>
      <div className="space-y-1">
        {row(teamA, 0)}
        {row(teamB, 1)}
      </div>
      {state.live && state.serverNumber != null && (
        <p className="text-xs text-muted-foreground">
          {t('score.server', { number: state.serverNumber })}
        </p>
      )}

      {rally ? (
        <div className="space-y-2 border-t border-border pt-2">
          <div className="flex items-center justify-between text-xs text-muted-foreground">
            <span>
              {t(state.live ? 'score.rallyLive' : 'score.rallyLast', { no: state.rallyNo })}
            </span>
            {rally.point_source && (
              <span>{t(`score.source.${rally.point_source}`, rally.point_source)}</span>
            )}
          </div>
          <p className="text-xs">{t('score.pointWonBy')}</p>
          <PointButtons rallyId={rally.id} pointTeamId={rally.point_team_id} teams={[teamA, teamB]} />
          {rally.ball?.winner_team_id && (
            // What the ball trajectory suggests; a hint, the buttons decide (SPEC §5.8a).
            // DE: Was die Ballbahn nahelegt; nur ein Hinweis, die Buttons entscheiden.
            <p
              className="text-xs text-muted-foreground"
              title={rally.ball.confidence === 'low' ? t('rallies.lowConfidence') : undefined}
            >
              {t('score.ballHint', {
                team: byId.get(rally.ball.winner_team_id)?.name ?? '—',
              })}
              {rally.ball.landing &&
                ` ${t('score.ballLanding', { landing: t(`rallies.${rally.ball.result ?? rally.ball.landing}`) })}`}
              {rally.ball.winner_by && ` ${t(`score.winnerBy.${rally.ball.winner_by}`)}`}
            </p>
          )}
          <details className="text-xs">
            <summary className="cursor-pointer text-muted-foreground">{t('score.more')}</summary>
            <div className="mt-2 space-y-2">
              <label className="block space-y-1">
                <span>{t('score.servingLabel')}</span>
                <Select
                  className="text-xs"
                  value={servingMode}
                  disabled={update.isPending}
                  onChange={(e) =>
                    update.mutate({
                      id: rally.id,
                      data: { serving_team_id: e.target.value === 'auto' ? null : e.target.value },
                    })
                  }
                >
                  <option value="auto">{t('score.servingAuto')}</option>
                  <option value={teamA.id}>{teamA.name}</option>
                  <option value={teamB.id}>{teamB.name}</option>
                </Select>
              </label>
              <label className="block space-y-1">
                <span>{t('score.setLabel')}</span>
                <Select
                  className="text-xs"
                  value={setMode}
                  disabled={update.isPending}
                  onChange={(e) =>
                    update.mutate({
                      id: rally.id,
                      data: {
                        set_start:
                          e.target.value === 'auto' ? null : e.target.value === 'new',
                      },
                    })
                  }
                >
                  <option value="auto">{t('score.setAuto')}</option>
                  <option value="new">{t('score.setNew')}</option>
                  <option value="continue">{t('score.setContinue')}</option>
                </Select>
              </label>
            </div>
          </details>
        </div>
      ) : (
        <p className="border-t border-border pt-2 text-xs text-muted-foreground">
          {t('score.noRally')}
        </p>
      )}
    </section>
  )
}
