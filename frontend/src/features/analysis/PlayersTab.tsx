import { useState } from 'react'

import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'

import { heatmapApi, statsApi, teamsApi, videosApi } from '@/lib/api'
import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button, buttonVariants } from '@/components/ui/button'
import { HeatmapCanvas } from './HeatmapCanvas'
import { parseScope, reliability, type Reliability } from './scope'
import { ScopeSelect } from './ScopeSelect'

// Tracks seen for less than this are usually fragments (a player lost and found again,
// people walking past); they are hidden by default so the table stays readable.
const SHORT_TRACK_S = 10
// A rally only lasts seconds. DE: Ein Ballwechsel dauert nur Sekunden.
const SHORT_IN_RALLY_S = 1

const MARK: Record<Reliability, string> = {
  good: 'bg-primary',
  fair: 'bg-warning',
  poor: 'bg-destructive',
}

interface PlayersTabProps {
  eventId: string
  /** Set or rally shown, as in the address (see scope.ts). */
  part: string
  onPartChange: (part: string) => void
  /** Opens the videos of the event, where the missing step is done. */
  onOpenVideos: () => void
}

export function PlayersTab({ eventId, part, onPartChange, onOpenVideos }: PlayersTabProps) {
  const { t } = useTranslation()
  const [selectedKey, setSelectedKey] = useState<string | null>(null)
  const [showShort, setShowShort] = useState(false)

  const scope = parseScope(part)
  const shortS = scope.rally_id ? SHORT_IN_RALLY_S : SHORT_TRACK_S
  const stats = useQuery({
    queryKey: ['event-stats', eventId, part],
    queryFn: () => statsApi.event(eventId, scope),
    placeholderData: keepPreviousData,
  })
  const videos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

  const all = Object.values(stats.data?.players ?? {}).sort((a, b) => b.visible_s - a.visible_s)
  const shortCount = all.filter((player) => player.number == null && player.visible_s < shortS).length
  const players = showShort
    ? all
    : all.filter((player) => player.number != null || player.visible_s >= shortS)
  const anyAssigned = all.some((player) => player.number != null)
  const selected = all.find((player) => player.key === selectedKey)
  const editorVideo = videos.data?.find((video) => video.status === 'processed') ?? videos.data?.[0]
  const teamName = (id: string | null) => teams.data?.find((team) => team.id === id)?.name ?? '—'

  const heatmap = useQuery({
    queryKey: ['heatmap', eventId, selected?.key, part],
    queryFn: () => heatmapApi.get(eventId, selected!.key, scope),
    // Until the new part has loaded, the player may not be in it.
    // DE: Bis der neue Abschnitt geladen ist, kommt der Spieler darin vielleicht nicht vor.
    enabled: !!selected && !stats.isPlaceholderData,
  })

  if (stats.isPending) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }

  const select = <ScopeSelect eventId={eventId} value={part} onChange={onPartChange} />

  if (stats.isError && !stats.data) {
    return (
      <div className="mt-4 space-y-3">
        {part && select}
        <ErrorState error={stats.error} onRetry={() => void stats.refetch()} />
      </div>
    )
  }

  if (all.length === 0 && part) {
    return (
      <div className="mt-4 space-y-3">
        {select}
        <p className="text-sm text-muted-foreground">{t('players.nobody')}</p>
      </div>
    )
  }

  if (all.length === 0) {
    return (
      <EmptyState text={t('players.empty')}>
        <Button onClick={onOpenVideos}>{t('event.toVideos')}</Button>
      </EmptyState>
    )
  }

  return (
    <div className="mt-4 space-y-3">
      {!anyAssigned && (
        <div className="flex flex-col items-start gap-3 rounded-lg border border-border bg-card p-3 text-sm sm:flex-row sm:items-center">
          <span className="flex-1">{t('players.unassignedHint')}</span>
          {editorVideo && (
            <Link
              to={`/events/${eventId}/videos/${editorVideo.id}/editor`}
              className={buttonVariants({ size: 'sm' })}
            >
              {t('players.openEditor')}
            </Link>
          )}
        </div>
      )}

      {select}

      <div className="grid gap-4 lg:grid-cols-[1fr_260px]">
        <div
          className={cn('overflow-x-auto', stats.isPlaceholderData && 'opacity-50')}
          aria-busy={stats.isPlaceholderData}
        >
          <table className="table-cards w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-muted-foreground">
                <th className="p-2">{t('players.track')}</th>
                <th className="p-2">{t('players.team')}</th>
                <th className="p-2">{t('players.time')}</th>
                <th className="p-2">{t('players.distance')}</th>
                <th className="p-2">{t('players.maxSpeed')}</th>
                <th className="p-2">{t('players.sprints')}</th>
                <th className="p-2">{t('players.seen')}</th>
              </tr>
            </thead>
            <tbody>
              {players.map((player) => (
                <tr
                  key={player.key}
                  onClick={() => setSelectedKey(player.key)}
                  className={
                    selectedKey === player.key
                      ? 'cursor-pointer bg-primary/10'
                      : 'cursor-pointer border-b border-border hover:bg-accent'
                  }
                >
                  <td className="p-2" data-label={t('players.track')}>
                    {/* The row is a mouse shortcut; the button is what the keyboard reaches.
                        DE: Die Zeile ist nur für die Maus; die Tastatur erreicht den Knopf. */}
                    <button
                      type="button"
                      aria-pressed={selectedKey === player.key}
                      className="rounded text-left font-medium underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      {player.label}
                    </button>
                  </td>
                  <td className="p-2" data-label={t('players.team')}>{teamName(player.team_id)}</td>
                  <td className="p-2 tabular-nums" data-label={t('players.time')}>
                    {scope.rally_id
                      ? t('format.seconds', { value: formatNumber(player.visible_s, 1) })
                      : `${formatNumber(player.visible_s / 60, 1)} ${t('players.min')}`}
                  </td>
                  <td className="p-2 tabular-nums" data-label={t('players.distance')}>
                    {t('format.metres', { value: formatNumber(player.distance_m, 1) })}
                  </td>
                  <td className="p-2 tabular-nums" data-label={t('players.maxSpeed')}>
                    {t('format.kmh', { value: formatNumber(player.max_speed_mps * 3.6, 1) })}
                  </td>
                  <td className="p-2 tabular-nums" data-label={t('players.sprints')}>
                    {player.sprints}
                  </td>
                  <td className="p-2 tabular-nums" data-label={t('players.seen')}>
                    <SeenShare visibleS={player.visible_s} estimatedS={player.estimated_s} />
                  </td>
                </tr>
              ))}
            </tbody>
            <caption className="caption-bottom p-2 text-left text-xs text-muted-foreground">
              {t('players.seenNote')}
              {scope.set_no ? ` ${t('players.setNote')}` : ''}
            </caption>
          </table>
          {shortCount > 0 && (
            <button
              type="button"
              onClick={() => setShowShort((value) => !value)}
              className="mt-2 text-sm text-muted-foreground underline hover:text-foreground"
            >
              {showShort ? t('players.hideShort') : t('players.showShort', { count: shortCount })}
            </button>
          )}
        </div>

        <div className="mx-auto w-full max-w-sm">
          {selected?.number != null && selected.team_id && (
            <Link
              to={`/teams/${selected.team_id}/players/${selected.number}`}
              className={cn(buttonVariants({ size: 'sm', variant: 'outline' }), 'mb-3 w-full')}
            >
              {t('profile.link')}
            </Link>
          )}
          {selected && heatmap.data ? (
            <HeatmapCanvas heatmap={heatmap.data.heatmap} />
          ) : selected && heatmap.isError ? (
            <ErrorState error={heatmap.error} onRetry={() => void heatmap.refetch()} />
          ) : (
            <p className="text-sm text-muted-foreground">
              {t(selected ? 'common.loading' : 'players.select')}
            </p>
          )}
        </div>
      </div>
    </div>
  )
}

/** How far the numbers of a player can be trusted: time seen against time guessed. */
function SeenShare({ visibleS, estimatedS }: { visibleS: number; estimatedS?: number | null }) {
  const { t } = useTranslation()
  const mark = reliability(visibleS, estimatedS)
  if (!mark) {
    return <span title={t('players.seenUnknown')}>—</span>
  }
  return (
    <span className="inline-flex items-center gap-2 whitespace-nowrap">
      <span className={cn('h-2 w-2 shrink-0 rounded-full', MARK[mark.level])} aria-hidden />
      {t('format.percent', { value: formatNumber(mark.seen * 100) })}
      <span className="text-xs text-muted-foreground">{t(`players.reliability.${mark.level}`)}</span>
    </span>
  )
}
