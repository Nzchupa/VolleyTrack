import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Minimap } from '@/features/player/Minimap'
import { PointButtons } from '@/features/score/PointButtons'
import { scoreApi, teamsApi, type BallHint } from '@/lib/api'
import { formatClock, formatNumber } from '@/lib/format'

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
      {landing && <span className="ml-1 text-xs text-muted-foreground">({landing})</span>}
      {hint.confidence === 'low' && <span className="ml-1 text-xs text-muted-foreground">?</span>}
    </span>
  )
}

interface RalliesTabProps {
  eventId: string
  /** Opens the videos of the event, where the missing step is done. */
  onOpenVideos: () => void
  /** Opens a video in the player at a time in seconds. */
  onWatch: (videoId: string, time: number) => void
  /** Opens the players' numbers for one rally. */
  onShowPlayers: (rallyId: string) => void
}

export function RalliesTab({ eventId, onOpenVideos, onWatch, onShowPlayers }: RalliesTabProps) {
  const { t } = useTranslation()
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
  const selectedRally = rallies.find((rally) => rally.id === selected)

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

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_260px]">
      <div className="space-y-2 overflow-x-auto">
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
              <th className="p-2">{t('rallies.duration')}</th>
              <th className="p-2">{t('rallies.serving')}</th>
              <th className="p-2">{t('rallies.point')}</th>
              {hasTeams && (
                <>
                  <th className="p-2">{t('rallies.set')}</th>
                  <th className="p-2">{t('rallies.score')}</th>
                  <th className="p-2">{t('rallies.pointWon')}</th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {rallies.map((rally, index) => (
              <tr
                key={rally.id}
                onClick={() => setSelected(rally.id)}
                className={
                  selected === rally.id
                    ? 'cursor-pointer bg-primary/10'
                    : 'cursor-pointer border-b border-border hover:bg-accent'
                }
              >
                <td className="p-2" data-label={t('rallies.no')}>
                  <button
                    type="button"
                    aria-pressed={selected === rally.id}
                    aria-label={t('rallies.showOnMap', { no: index + 1 })}
                    className="rounded text-left font-medium underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {index + 1}
                  </button>
                </td>
                <td className="p-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={(event) => {
                      event.stopPropagation()
                      onWatch(rally.video_id, rally.frame_start / rally.fps)
                    }}
                  >
                    <Play size={14} />
                    {t('rallies.watch')}
                  </Button>
                </td>
                <td className="p-2 tabular-nums" data-label={t('rallies.start')}>
                  {formatClock(rally.frame_start / rally.fps)}
                </td>
                <td className="p-2 tabular-nums" data-label={t('rallies.duration')}>
                  {t('format.seconds', {
                    value: formatNumber((rally.frame_end - rally.frame_start) / rally.fps, 1),
                  })}
                </td>
                <td className="p-2" data-label={t('rallies.serving')}>
                  {teamName(rally.serving_team_id)}
                </td>
                <td className="p-2" data-label={t('rallies.point')}>
                  <BallCell hint={rally.ball} teamName={teamName} />
                </td>
                {hasTeams && (
                  <>
                    <td className="p-2 tabular-nums" data-label={t('rallies.set')}>
                      {rally.set_no}
                    </td>
                    <td className="p-2 tabular-nums" data-label={t('rallies.score')}>
                      {rally.points_after ? `${rally.points_after[0]}:${rally.points_after[1]}` : ''}
                    </td>
                    <td className="p-2 sm:min-w-40" data-label={t('rallies.pointWon')}>
                      <PointButtons
                        rallyId={rally.id}
                        pointTeamId={rally.point_team_id}
                        teams={pair}
                        size="sm"
                      />
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
          <caption className="caption-bottom p-2 text-left text-xs text-muted-foreground">
            {t('rallies.ballHint')}
          </caption>
        </table>
      </div>

      <div className="mx-auto w-full max-w-sm">
        {selectedRally ? (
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
        ) : (
          <p className="text-sm text-muted-foreground">{t('rallies.select')}</p>
        )}
      </div>
    </div>
  )
}
