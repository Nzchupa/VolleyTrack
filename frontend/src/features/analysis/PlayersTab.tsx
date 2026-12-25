import { useState } from 'react'

import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button, buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Chips } from '@/components/ui/chips'
import {
  actionsApi,
  measuresApi,
  statsApi,
  videosApi,
  type Measured,
  type PlayerActions,
  type PlayerMeasures,
  type PlayerStats,
} from '@/lib/api'
import { formatNumber } from '@/lib/format'
import { useMediaQuery } from '@/lib/useMediaQuery'

import { PlayerPanel } from './PlayerPanel'
import { PlusMinusView } from './PlusMinusView'
import { parseScope, reliability } from './scope'
import { ScopeSelect } from './ScopeSelect'
import { SeenShare } from './SeenShare'
import { sortRows, StatsTable, type StatsColumn, type StatsRow } from './StatsTable'
import { useEventTeams } from './useEventTeams'

// Tracks seen for less than this are usually fragments (a player lost and found again,
// people walking past); they are hidden by default so the table stays readable.
const SHORT_TRACK_S = 10
// A rally only lasts seconds. DE: Ein Ballwechsel dauert nur Sekunden.
const SHORT_IN_RALLY_S = 1

const VIEWS = ['', 'plusminus'] as const

interface PlayersTabProps {
  eventId: string
  /** Set or rally shown, as in the address (see scope.ts). */
  part: string
  onPartChange: (part: string) => void
  /** Numbers of the players or their plus-minus; as in the address. */
  view: string
  onViewChange: (view: string) => void
  /** Key of the player whose details are open. */
  playerKey: string | null
  onPlayerChange: (key: string | null) => void
  /** Opens the videos of the event, where the missing step is done. */
  onOpenVideos: () => void
  onOpenRallies: () => void
  /** Opens a video at a time. */
  onWatch: (videoId: string, time: number) => void
}

interface Row extends StatsRow {
  stats: PlayerStats
  actions: PlayerActions | null
  measures?: PlayerMeasures
}

export function PlayersTab({
  eventId,
  part,
  onPartChange,
  view,
  onViewChange,
  playerKey,
  onPlayerChange,
  onOpenVideos,
  onOpenRallies,
  onWatch,
}: PlayersTabProps) {
  const { t } = useTranslation()
  const [showShort, setShowShort] = useState(false)
  // Where the details fit beside the table; otherwise they open under the row.
  // DE: Wo die Details neben die Tabelle passen; sonst öffnen sie unter der Zeile.
  const wide = useMediaQuery('(min-width: 1024px)')

  const scope = parseScope(part)
  const shortS = scope.rally_id ? SHORT_IN_RALLY_S : SHORT_TRACK_S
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
  // Under the key of the stats, so that whatever changes those reloads this as well. Extra
  // numbers: the table does not wait for them.
  // DE: Unter dem Schlüssel der Statistik, damit alles, was sie ändert, auch dies neu lädt.
  const measures = useQuery({
    queryKey: ['event-stats', eventId, part, 'measures'],
    queryFn: () => measuresApi.event(eventId, scope),
    placeholderData: keepPreviousData,
  })
  const videos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId) })
  const teams = useEventTeams(eventId)

  const views = (
    <Chips
      label={t('players.view')}
      value={view}
      onChange={onViewChange}
      items={VIEWS.map((value) => ({ value, label: t(`players.views.${value || 'table'}`) }))}
    />
  )
  if (view === 'plusminus') {
    // One rally says nothing here: show the whole event (DE: ein Ballwechsel sagt hier nichts).
    const inSet = scope.set_no ? part : ''
    return (
      <div className="mt-4 space-y-4">
        {views}
        <ScopeSelect eventId={eventId} value={inSet} onChange={onPartChange} withRallies={false} />
        <PlusMinusView
          eventId={eventId}
          part={inSet}
          onOpenRallies={onOpenRallies}
          onWatch={onWatch}
        />
      </div>
    )
  }

  if (stats.isPending) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }

  const select = (
    <>
      {views}
      <ScopeSelect eventId={eventId} value={part} onChange={onPartChange} />
    </>
  )

  if (stats.isError && !stats.data) {
    return (
      <div className="mt-4 space-y-3">
        {part && select}
        <ErrorState error={stats.error} onRetry={() => void stats.refetch()} />
      </div>
    )
  }

  const tagged = actions.data?.players ?? []
  const all: Row[] = Object.values(stats.data?.players ?? {})
    .sort((a, b) => b.visible_s - a.visible_s)
    .map((player) => ({
      key: player.key,
      label: player.label,
      number: player.number,
      teamId: player.team_id,
      stats: player,
      actions:
        (player.number != null &&
          tagged.find((row) => row.team_id === player.team_id && row.number === player.number)) ||
        null,
      measures: measures.data?.players[player.key],
    }))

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

  const isShort = (row: Row) => row.number == null && row.stats.visible_s < shortS
  const shortCount = all.filter(isShort).length
  const rows = showShort ? all : all.filter((row) => !isShort(row))
  const anyAssigned = all.some((row) => row.number != null)
  const editorVideo = videos.data?.find((video) => video.status === 'processed') ?? videos.data?.[0]
  // Beside the table there is always somebody, the first of the list until one is picked.
  // DE: Neben der Tabelle steht immer jemand, bis zur Auswahl der Erste der Liste.
  const first = teams
    .map(
      (team) =>
        sortRows(
          rows.filter((row) => row.teamId === team.id),
          undefined,
          true,
        )[0],
    )
    .find(Boolean)
  const selected =
    all.find((row) => row.key === playerKey) ?? (wide ? (first ?? rows[0]) : undefined)

  const whole = !scope.rally_id
  /** The best of a player, marked as an estimate: "≈ 62". */
  const estimate = (measured: Measured | null | undefined, unit: number) =>
    measured
      ? t('players.measures.value', { value: formatNumber(measured.moments[0].value * unit) })
      : '—'
  const columns: StatsColumn<Row>[] = [
    {
      key: 'time',
      label: t(whole ? 'players.columns.minutes' : 'players.columns.seconds'),
      hint: t('players.time'),
      value: ({ stats }) => stats.visible_s,
      render: ({ stats }) => formatNumber(whole ? stats.visible_s / 60 : stats.visible_s, 1),
      from: 'sm',
    },
    {
      key: 'distance',
      label: t('players.columns.distance'),
      value: ({ stats }) => stats.distance_m,
      render: ({ stats }) => formatNumber(stats.distance_m),
      bar: true,
    },
    {
      key: 'perMin',
      label: t('players.columns.perMin'),
      hint: t('profile.perMin'),
      value: ({ stats }) => stats.distance_per_min,
      render: ({ stats }) => formatNumber(stats.distance_per_min, 1),
      // Makes room for jumps and serves; the player's card has it too.
      // DE: Macht Platz für Sprünge und Aufschläge; die Spielerkarte zeigt es auch.
      from: all.some(({ measures }) => measures) ? '2xl' : 'sm',
    },
    {
      key: 'speed',
      label: t('players.columns.maxSpeed'),
      hint: t('players.maxSpeed'),
      value: ({ stats }) => stats.max_speed_mps,
      render: ({ stats }) => formatNumber(stats.max_speed_mps * 3.6, 1),
    },
    {
      key: 'sprints',
      label: t('players.sprints'),
      value: ({ stats }) => stats.sprints,
      render: ({ stats }) => stats.sprints,
      from: '2xl',
    },
    ...(all.some((row) => row.measures?.jumps)
      ? ([
          {
            key: 'jump',
            label: t('players.measures.jumpColumn'),
            hint: t('players.measures.jumpHint'),
            value: ({ measures }) => measures?.jumps?.moments[0].value ?? null,
            render: ({ measures }) => estimate(measures?.jumps, 100),
            from: 'sm',
          },
        ] satisfies StatsColumn<Row>[])
      : []),
    ...(all.some((row) => row.measures?.serves)
      ? ([
          {
            key: 'serve',
            label: t('players.measures.serveColumn'),
            hint: t('players.measures.serveHint'),
            value: ({ measures }) => measures?.serves?.moments[0].value ?? null,
            render: ({ measures }) => estimate(measures?.serves, 3.6),
            from: 'sm',
          },
        ] satisfies StatsColumn<Row>[])
      : []),
    ...(tagged.length > 0
      ? ([
          {
            key: 'points',
            label: t('players.columns.points'),
            hint: t('actions.column.points'),
            value: ({ actions }) => actions?.points ?? 0,
            render: ({ actions }) => actions?.points ?? 0,
            bar: true,
          },
          {
            key: 'errors',
            label: t('actions.column.errors'),
            value: ({ actions }) => actions?.errors ?? 0,
            render: ({ actions }) => actions?.errors ?? 0,
            from: 'sm',
          },
        ] satisfies StatsColumn<Row>[])
      : []),
    {
      key: 'seen',
      label: t('players.seen'),
      value: ({ stats }) => reliability(stats.visible_s, stats.estimated_s)?.seen ?? null,
      render: ({ stats }) => (
        <SeenShare visibleS={stats.visible_s} estimatedS={stats.estimated_s} />
      ),
      from: 'sm',
    },
  ]

  const panel = selected && (
    <PlayerPanel
      eventId={eventId}
      part={part}
      player={selected.stats}
      teamName={teams.find((team) => team.id === selected.teamId)?.name ?? t('players.noTeam')}
      actions={selected.actions}
      measures={selected.measures}
      onWatch={onWatch}
      ready={!stats.isPlaceholderData}
    />
  )

  return (
    <div className="mt-4 space-y-4">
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

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div>
          <StatsTable
            rows={rows}
            columns={columns}
            teams={teams}
            stale={stats.isPlaceholderData}
            selectedKey={selected?.key ?? null}
            onSelect={(row) => onPlayerChange(!wide && row.key === selected?.key ? null : row.key)}
            details={!wide && panel}
            caption={`${t('players.sortHint')} ${t('players.seenNote')}${
              scope.set_no ? ` ${t('players.setNote')}` : ''
            }`}
          />
          {shortCount > 0 && (
            <button
              type="button"
              onClick={() => setShowShort((value) => !value)}
              className="min-h-11 text-sm text-muted-foreground underline hover:text-foreground"
            >
              {showShort ? t('players.hideShort') : t('players.showShort', { count: shortCount })}
            </button>
          )}
        </div>
        {wide && <Card className="self-start">{panel}</Card>}
      </div>
      {(measures.data?.outdated.length ?? 0) > 0 && (
        <p className="text-sm text-muted-foreground">{t('players.measures.outdated')}</p>
      )}
    </div>
  )
}
