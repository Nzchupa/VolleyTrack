import { Fragment, useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Minimap } from '@/features/player/Minimap'
import { ReviewCard } from '@/features/review/ReviewCard'
import { PointButtons } from '@/features/score/PointButtons'
import { ScoreCheckCard } from '@/features/score/ScoreCheckCard'
import { scoreApi, teamsApi, type BallHint } from '@/lib/api'
import { formatClock, formatNumber } from '@/lib/format'
import { useMediaQuery } from '@/lib/useMediaQuery'
import { cn } from '@/lib/utils'

import { parseScope } from './scope'
import { ScopeSelect } from './ScopeSelect'
import { ralliesIn } from './summary'

function BallCell({
  hint,
  teamName,
}: {
  hint: BallHint | null | undefined
  teamName: (id: string | null) => string
}) {
  const { t } = useTranslation()
  if (!hint) {
    return <span className="text-muted-foreground">{t('rallies.noBall')}</span>
  }
  const landing = hint.landing ? t(`rallies.${hint.result ?? hint.landing}`) : null
  return (
    <span title={hint.confidence === 'low' ? t('rallies.lowConfidence') : undefined}>
      {hint.winner_team_id ? teamName(hint.winner_team_id) : '—'}
      {landing && (
        <span className="ml-1 text-xs sm:ml-0 sm:block text-muted-foreground">({landing})</span>
      )}
      {hint.confidence === 'low' && <span className="ml-1 text-xs text-muted-foreground sm:ml-0 sm:block">{t('rallies.unsure')}</span>}
    </span>
  )
}

interface RalliesTabProps {
  eventId: string
  /** Set shown, as in the address (see scope.ts). */
  part: string
  onPartChange: (part: string) => void
  /** Opens the videos of the event, where the missing step is done. */
  onOpenVideos: () => void
  /** Opens a video in the player at a time in seconds. */
  onWatch: (videoId: string, time: number) => void
  /** Opens the players' numbers for one rally. */
  onShowPlayers: (rallyId: string) => void
  /** Opens the check of the doubtful rallies. */
  onReview: () => void
  /** Opens the check against the real score. */
  onCheckScore: () => void
}

export function RalliesTab({
  eventId,
  part: givenPart,
  onPartChange,
  onOpenVideos,
  onWatch,
  onShowPlayers,
  onReview,
  onCheckScore,
}: RalliesTabProps) {
  const { t } = useTranslation()
  // Beside the list where there is room, otherwise under the chosen rally.
  // DE: Neben der Liste, wo Platz ist, sonst unter dem gewählten Ballwechsel.
  const wide = useMediaQuery('(min-width: 1024px)')
  const [selected, setSelected] = useState<string | null>(null)

  // All rallies of the event in video order, with the derived score (SPEC §5.8a).
  // DE: Alle Ballwechsel der Veranstaltung in Videoreihenfolge, mit Spielstand.
  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const byId = new Map((teams.data ?? []).map((team) => [team.id, team]))
  const teamName = (id: string | null) => (id ? byId.get(id)?.name : undefined) ?? '—'
  const rallies = score.data?.rallies ?? []
  const pair = [byId.get(score.data?.team_a_id ?? ''), byId.get(score.data?.team_b_id ?? '')]
  const hasTeams = !score.data?.needs_teams && pair.every(Boolean)
  const part = givenPart.startsWith('set:') ? givenPart : ''
  const { set_no } = parseScope(part)
  const shown = new Set(ralliesIn(rallies, { set_no }))
  const selectedRally =
    rallies.find((rally) => rally.id === selected) ??
    (wide ? rallies.find((rally) => shown.has(rally)) : undefined)

  if (score.isPending) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (score.isError && !score.data) {
    return <ErrorState error={score.error} onRetry={() => void score.refetch()} />
  }

  if (rallies.length === 0) {
    return (
      <EmptyState text={t('rallies.empty')}>
        <Button onClick={onOpenVideos}>{t('event.toVideos')}</Button>
      </EmptyState>
    )
  }

  const map = selectedRally && (
    <div className="space-y-3">
      <Minimap
        videoId={selectedRally.video_id}
        fps={selectedRally.fps}
        currentTime={selectedRally.frame_start / selectedRally.fps}
      />
      <Button
        size="sm"
        variant="outline"
        className="w-full"
        onClick={() => onShowPlayers(selectedRally.id)}
      >
        {t('rallies.players')}
      </Button>
    </div>
  )

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_260px]">
      <div className="space-y-3 overflow-x-auto">
        <ScoreCheckCard eventId={eventId} onOpen={onCheckScore} />
        <ReviewCard eventId={eventId} onReview={onReview} />
        <ScopeSelect eventId={eventId} value={part} onChange={onPartChange} withRallies={false} />
        {hasTeams && score.data && score.data.sets.length > 0 && (
          <p className="text-sm">
            <span className="font-semibold">
              {t('score.match', { a: score.data.sets_won[0], b: score.data.sets_won[1] })}
            </span>{' '}
            <span className="text-muted-foreground">
              ({score.data.sets.map((set) => `${set.points[0]}:${set.points[1]}`).join(', ')})
            </span>
          </p>
        )}
        {!hasTeams && <p className="text-sm text-muted-foreground">{t('score.needsTeams')}</p>}
        <table className="table-cards w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground">
              <th className="p-2">{t('rallies.no')}</th>
              <th className="p-2">
                <span className="sr-only">{t('rallies.watch')}</span>
              </th>
              <th className="p-2">{t('rallies.start')}</th>
              <th className="p-2">{t('rallies.serving')}</th>
              <th className="p-2">{t('rallies.point')}</th>
              {hasTeams && (
                <>
                  <th className="p-2">{t('rallies.score')}</th>
                  <th className="p-2">{t('rallies.pointWon')}</th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {rallies.map((rally, index) => {
              // Numbers stay those of the event, also when one set is shown.
              // DE: Die Nummern bleiben die des Events, auch wenn nur ein Satz zu sehen ist.
              if (!shown.has(rally)) return null
              const set =
                hasTeams && rally.set_no !== rallies[index - 1]?.set_no
                  ? score.data?.sets.find((item) => item.set_no === rally.set_no)
                  : undefined
              return (
                <Fragment key={rally.id}>
                  {set && (
                    <tr className="max-sm:!border-0 max-sm:!bg-transparent">
                      <th
                        scope="rowgroup"
                        colSpan={7}
                        className="px-2 pb-2 pt-5 text-left font-semibold tabular-nums"
                      >
                        {t('scope.set', { no: set.set_no, a: set.points[0], b: set.points[1] })}
                      </th>
                    </tr>
                  )}
                  <tr
                    onClick={() => setSelected(!wide && selected === rally.id ? null : rally.id)}
                    className={cn(
                      // On a phone: number, video and score in one line, the rest below.
                      // DE: Am Handy Nummer, Video und Stand in einer Zeile, der Rest darunter.
                      'cursor-pointer max-sm:!flex max-sm:flex-wrap',
                      selectedRally === rally
                        ? 'bg-secondary'
                        : 'border-b border-border hover:bg-accent',
                    )}
                  >
                    <td className="p-2">
                      <button
                        type="button"
                        aria-pressed={selectedRally === rally}
                        aria-label={t('rallies.showOnMap', { no: index + 1 })}
                        className="rounded text-left font-medium underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                      >
                        №{index + 1}
                      </button>
                    </td>
                    <td className="p-2">
                      <Button
                        size="icon"
                        variant="outline"
                        aria-label={t('rallies.watch')}
                        title={t('rallies.watch')}
                        onClick={(event) => {
                          event.stopPropagation()
                          onWatch(rally.video_id, rally.frame_start / rally.fps)
                        }}
                      >
                        <Play size={16} />
                      </Button>
                    </td>
                    <td className="whitespace-nowrap p-2 tabular-nums max-sm:!hidden">
                      {formatClock(rally.frame_start / rally.fps)}
                      <span className="text-muted-foreground" title={t('rallies.duration')}>
                        {' · '}
                        {t('format.seconds', {
                          value: formatNumber((rally.frame_end - rally.frame_start) / rally.fps, 1),
                        })}
                      </span>
                    </td>
                    <td
                      className="max-w-28 truncate p-2 max-sm:!hidden"
                      title={teamName(rally.serving_team_id)}
                    >
                      {teamName(rally.serving_team_id)}
                    </td>
                    <td
                      className="p-2 max-sm:order-1 max-sm:basis-full"
                      data-label={t('rallies.point')}
                    >
                      <BallCell hint={rally.ball} teamName={teamName} />
                    </td>
                    {hasTeams && (
                      <>
                        <td
                          className="p-2 font-semibold tabular-nums max-sm:ml-auto"
                          title={t('rallies.score')}
                        >
                          {rally.points_after
                            ? `${rally.points_after[0]}:${rally.points_after[1]}`
                            : ''}
                        </td>
                        <td className="p-2 max-sm:order-2 max-sm:basis-full ">
                          <div className="flex min-w-0 flex-1 sm:w-48">
                            <PointButtons
                              rallyId={rally.id}
                              pointTeamId={rally.point_team_id}
                              teams={pair}
                              size="sm"
                            />
                          </div>
                        </td>
                      </>
                    )}
                  </tr>
                  {!wide && selectedRally === rally && (
                    <tr>
                      <td colSpan={7} className="p-2 max-sm:!block">
                        <div className="mx-auto max-w-xs">{map}</div>
                      </td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
          <caption className="caption-bottom p-2 text-left text-xs text-muted-foreground">
            {t('rallies.ballHint')}
          </caption>
        </table>
      </div>

      {wide && <div className="sticky top-4 self-start">{map}</div>}
    </div>
  )
}
