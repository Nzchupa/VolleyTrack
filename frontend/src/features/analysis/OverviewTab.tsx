import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { useTheme } from '@/app/theme'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { actionsApi, scoreApi, statsApi, type Team } from '@/lib/api'
import { teamSeriesColors } from '@/lib/canvas'
import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

import { LeadChart } from './LeadChart'
import { parseScope } from './scope'
import { ScopeSelect } from './ScopeSelect'
import { pointRuns } from './runs'
import { RunsList } from './RunsList'
import { leaders, leadSteps, ralliesIn, teamSummary, type LeaderKey, type Share } from './summary'
import { useEventTeams } from './useEventTeams'

const LEADERS: LeaderKey[] = ['points', 'attacks', 'distance', 'speed']

interface OverviewTabProps {
  eventId: string
  /** Set shown, as in the address (see scope.ts). */
  part: string
  onPartChange: (part: string) => void
  onOpenVideos: () => void
  onOpenRallies: () => void
  onWatch: (videoId: string, time: number) => void
  onShowPlayer: (playerKey: string) => void
}

/** The event at a glance: score, course of the sets, both teams side by side, best players. */
export function OverviewTab({
  eventId,
  part: givenPart,
  onPartChange,
  onOpenVideos,
  onOpenRallies,
  onWatch,
  onShowPlayer,
}: OverviewTabProps) {
  const { t } = useTranslation()
  // A single rally has no course and no leaders: show the whole event instead.
  // DE: Ein einzelner Ballwechsel hat keinen Verlauf: stattdessen das ganze Event zeigen.
  const part = givenPart.startsWith('set:') ? givenPart : ''
  const scope = parseScope(part)
  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const stats = useQuery({
    queryKey: ['event-stats', eventId, part],
    queryFn: () => statsApi.event(eventId, scope),
    placeholderData: keepPreviousData,
  })
  const actions = useQuery({
    queryKey: ['event-actions', eventId, part],
    queryFn: () => actionsApi.event(eventId, scope),
    placeholderData: keepPreviousData,
  })
  const teams = useEventTeams(eventId)
  // The colours of the teams are checked against the theme.
  useTheme()

  const failed = [score, stats, actions].find((query) => query.isError && !query.data)
  if (failed) {
    return (
      <div className="mt-4">
        <ErrorState error={failed.error!} onRetry={() => void failed.refetch()} />
      </div>
    )
  }
  if (!score.data || !stats.data || !actions.data) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }

  const players = Object.values(stats.data.players ?? {})
  const tagged = actions.data.players ?? []
  const allRallies = score.data.rallies ?? []
  if (players.length === 0 && allRallies.length === 0 && !part) {
    return (
      <EmptyState text={t('players.empty')}>
        <Button onClick={onOpenVideos}>{t('event.toVideos')}</Button>
      </EmptyState>
    )
  }

  const teamOf = (id: string | null) => teams.find((team) => team.id === id)
  const a = teamOf(score.data.team_a_id)
  const b = teamOf(score.data.team_b_id)
  const rallies = ralliesIn(allRallies, scope)
  const colors = teamSeriesColors(a?.color_primary, b?.color_primary)
  const withoutWinner = rallies.filter(
    (rally) => !rally.point_team_id && rally.point_source !== 'manual',
  ).length
  const sets = (score.data.sets ?? []).filter((set) => !scope.set_no || set.set_no === scope.set_no)
  const courses = sets
    .map((set) => ({ set, steps: leadSteps(allRallies, set.set_no) }))
    .filter(({ steps }) => steps.length > 1)
  const runs = pointRuns(rallies)
  const limit = Math.max(
    2,
    ...courses.flatMap(({ steps }) => steps.map((step) => Math.abs(step.lead))),
  )
  // The coach asks about the own players; without "Моя команда" both teams compete.
  // DE: Gefragt sind die eigenen Spieler; ohne „Моя команда“ zählen beide Teams.
  const mine = [a, b].find((team) => team?.is_mine)
  const own = <T extends { team_id: string | null }>(rows: T[]) =>
    mine ? rows.filter((row) => row.team_id === mine.id) : rows
  const best = leaders(own(players), own(tagged))
  const stale = stats.isPlaceholderData || actions.isPlaceholderData
  const value: Record<LeaderKey, (n: number) => string> = {
    points: String,
    attacks: String,
    distance: (n) => t('format.metres', { value: formatNumber(n) }),
    speed: (n) => t('format.kmh', { value: formatNumber(n * 3.6, 1) }),
  }

  return (
    <div className="mt-4 space-y-6">
      <ScopeSelect eventId={eventId} value={part} onChange={onPartChange} withRallies={false} />

      {a && b && score.data.sets.length > 0 && (
        <p className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <span className="font-display text-3xl font-bold tabular-nums">
            {(sets.length === 1 ? sets[0].points : score.data.sets_won).join(':')}
          </span>
          <span className="font-medium">
            {a.name} — {b.name}
          </span>
          {sets.length > 1 && (
            <span className="text-sm text-muted-foreground tabular-nums">
              {t('overview.bySets')} {score.data.sets.map((set) => set.points.join(':')).join(', ')}
            </span>
          )}
        </p>
      )}

      {withoutWinner > 0 && a && b && (
        <div className="flex flex-col items-start gap-3 rounded-lg border border-border bg-card p-3 text-sm sm:flex-row sm:items-center">
          <span className="flex-1">
            {t('overview.withoutWinner', { count: withoutWinner, total: rallies.length })}
          </span>
          <Button size="sm" variant="outline" onClick={onOpenRallies}>
            {t('overview.toRallies')}
          </Button>
        </div>
      )}

      <section className={cn('space-y-3', stale && 'opacity-50')} aria-busy={stale}>
        <h2 className="text-xl font-semibold">
          {t('overview.leaders')}
          {mine && <span className="text-muted-foreground"> · {mine.name}</span>}
        </h2>
        {LEADERS.some((key) => best[key]) ? (
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {LEADERS.map((key) => {
              const leader = best[key]
              if (!leader) return null
              const open = `player:${leader.teamId}:${leader.number}`
              const known = players.some((player) => player.key === open)
              return (
                <button
                  key={key}
                  type="button"
                  disabled={!known}
                  onClick={() => onShowPlayer(open)}
                  className="flex flex-col items-start rounded-lg border border-border bg-card p-3 text-left transition-colors enabled:hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:p-4"
                >
                  <span className="block text-sm text-muted-foreground">
                    {t(`overview.leader.${key}`)}
                  </span>
                  <span className="mt-1 block font-display text-3xl font-bold">
                    №{leader.number}
                  </span>
                  <span className="block text-sm tabular-nums">
                    {value[key](leader.value)}
                    {!mine && ` · ${teamOf(leader.teamId)?.name ?? '—'}`}
                    {leader.tied.length > 0 && (
                      <span className="text-muted-foreground">
                        {' · '}
                        {t('overview.tied', {
                          numbers: leader.tied.map((number) => `№${number}`).join(', '),
                        })}
                      </span>
                    )}
                  </span>
                </button>
              )
            })}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">{t('overview.noLeaders')}</p>
        )}
      </section>

      <div className="grid items-start gap-6 xl:grid-cols-2">
        {a && b && (
          <section className={cn('space-y-3', stale && 'opacity-50')} aria-busy={stale}>
            <h2 className="text-xl font-semibold">{t('overview.teams')}</h2>
            <Card>
              <TeamComparison
                teams={[a, b]}
                colors={colors}
                summaries={[
                  teamSummary(a.id, rallies, tagged, players),
                  teamSummary(b.id, rallies, tagged, players),
                ]}
                hasPoints={withoutWinner < rallies.length}
                hasActions={tagged.length > 0}
              />
            </Card>
          </section>
        )}
        <div className="space-y-6">
          {a && b && courses.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-xl font-semibold">{t('overview.course')}</h2>
              <div
                className={cn('grid gap-3', courses.length > 1 && 'sm:grid-cols-2 xl:grid-cols-1')}
              >
                {courses.map(({ set, steps }) => (
                  <Card key={set.set_no} className="min-w-0">
                    <h3 className="mb-2 font-semibold tabular-nums">
                      {t('scope.set', { no: set.set_no, a: set.points[0], b: set.points[1] })}
                    </h3>
                    <LeadChart
                      steps={steps}
                      teams={[a.name, b.name]}
                      colors={colors}
                      limit={limit}
                      onWatch={onWatch}
                    />
                  </Card>
                ))}
              </div>
              <p className="text-sm text-muted-foreground">{t('overview.courseHint')}</p>
            </section>
          )}
          {a && b && runs.length > 0 && (
            <section className="space-y-3">
              <h2 className="text-xl font-semibold">{t('runs.title')}</h2>
              <RunsList runs={runs} teams={[a, b]} colors={colors} onWatch={onWatch} />
              <p className="text-sm text-muted-foreground">
                {t('runs.hint')} {withoutWinner > 0 && t('runs.withoutWinner')}
              </p>
            </section>
          )}
        </div>
      </div>
    </div>
  )
}

interface TeamComparisonProps {
  teams: [Team, Team]
  colors: [string, string]
  summaries: [ReturnType<typeof teamSummary>, ReturnType<typeof teamSummary>]
  hasPoints: boolean
  hasActions: boolean
}

/** One line per measure, the teams on either side of its name. */
function TeamComparison({ teams, colors, summaries, hasPoints, hasActions }: TeamComparisonProps) {
  const { t } = useTranslation()
  type Summary = TeamComparisonProps['summaries'][number]
  const share = ({ won, of }: Share) =>
    of > 0 ? t('overview.share', { won, of, share: formatNumber((won / of) * 100) }) : '—'
  const count = (key: 'points' | 'aces' | 'attackPoints' | 'blockPoints' | 'errors') => ({
    key,
    size: (team: Summary) => team[key],
    text: (team: Summary) => String(team[key]),
  })
  const ratio = (key: 'serve' | 'receive') => ({
    key,
    size: (team: Summary) => (team[key].of > 0 ? team[key].won / team[key].of : 0),
    text: (team: Summary) => share(team[key]),
  })
  const lines = [
    ...(hasPoints ? [count('points'), ratio('serve'), ratio('receive')] : []),
    ...(hasActions
      ? [count('aces'), count('attackPoints'), count('blockPoints'), count('errors')]
      : []),
    {
      key: 'distance',
      size: (team: Summary) => team.distanceM,
      text: (team: Summary) => t('format.metres', { value: formatNumber(team.distanceM) }),
    },
    {
      key: 'speed',
      size: (team: Summary) => team.maxSpeedMps,
      text: (team: Summary) => t('format.kmh', { value: formatNumber(team.maxSpeedMps * 3.6, 1) }),
    },
  ]
  return (
    <table className="w-full table-fixed text-sm">
      <thead>
        <tr>
          {teams.map((team, index) => (
            <th
              key={team.id}
              scope="col"
              className={cn('pb-2 font-semibold', index === 0 ? 'text-left' : 'text-right')}
            >
              <span className={cn('flex items-center gap-2', index === 1 && 'flex-row-reverse')}>
                <span
                  aria-hidden
                  className="h-2 w-2 shrink-0 rounded-full"
                  style={{ backgroundColor: colors[index] }}
                />
                <span className="min-w-0 break-words">{team.name}</span>
              </span>
            </th>
          ))}
        </tr>
      </thead>
      {lines.map((line) => {
        const top = Math.max(...summaries.map(line.size))
        return (
          <tbody key={line.key}>
            <tr>
              <th
                scope="rowgroup"
                colSpan={2}
                className="pt-3 text-center font-normal text-muted-foreground"
              >
                {t(`overview.measure.${line.key}`)}
              </th>
            </tr>
            <tr>
              {summaries.map((team, index) => (
                <td key={index} className={index === 0 ? 'pr-0.5' : 'pl-0.5 text-right'}>
                  <span className="font-display text-lg font-semibold tabular-nums">
                    {line.text(team)}
                  </span>
                  <span aria-hidden className="mt-1 flex h-2 bg-secondary">
                    <span
                      className={index === 0 ? 'ml-auto rounded-l' : 'rounded-r'}
                      style={{
                        width: `${top > 0 ? (line.size(team) / top) * 100 : 0}%`,
                        backgroundColor: colors[index],
                      }}
                    />
                  </span>
                </td>
              ))}
            </tr>
          </tbody>
        )
      })}
    </table>
  )
}
