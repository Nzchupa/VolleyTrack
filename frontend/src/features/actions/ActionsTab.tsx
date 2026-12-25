import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Binoculars } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button, buttonVariants } from '@/components/ui/button'
import { Chips } from '@/components/ui/chips'
import { parseScope } from '@/features/analysis/scope'
import { ScopeSelect } from '@/features/analysis/ScopeSelect'
import { StatsTable, type StatsColumn, type StatsRow } from '@/features/analysis/StatsTable'
import { useEventTeams } from '@/features/analysis/useEventTeams'
import { actionsApi, eventsApi, type PlayerActions, type Team } from '@/lib/api'
import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

import { AttackView } from './AttackView'
import { DefenceView } from './DefenceView'
import { PairsTable } from './PairsTable'
import { ReceptionView } from './ReceptionView'
import { ShotView } from './ShotView'
import { useShots } from './useShots'

interface ActionsTabProps {
  eventId: string
  /** Set or rally shown, as in the address (see scope.ts). */
  part: string
  onPartChange: (part: string) => void
  onOpenVideos: () => void
  /** Table, map of the attacks and serves, or receptions; as in the address. */
  view: string
  onViewChange: (view: string) => void
  /** Opens a video in the player at a time in seconds. */
  onWatch: (videoId: string, time: number) => void
  /** Opens everything about one player. */
  onShowPlayer: (playerKey: string) => void
}

const VIEWS = ['', 'shots', 'attack', 'pairs', 'reception', 'defence'] as const

type Row = StatsRow & PlayerActions

/** Numbers per player from the actions found by the program and tagged by hand. */
export function ActionsTab({
  eventId,
  part,
  onPartChange,
  onOpenVideos,
  view,
  onViewChange,
  onWatch,
  onShowPlayer,
}: ActionsTabProps) {
  const { t } = useTranslation()
  const stats = useQuery({
    queryKey: ['event-actions', eventId, part],
    queryFn: () => actionsApi.event(eventId, parseScope(part)),
    placeholderData: keepPreviousData,
  })
  const teams = useEventTeams(eventId)

  if (stats.isPending) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (stats.isError && !stats.data) {
    return (
      <div className="mt-4">
        <ErrorState error={stats.error} onRetry={() => void stats.refetch()} />
      </div>
    )
  }
  const { players = [], unknown_points: unknownPoints = 0, auto = 0 } = stats.data ?? {}
  if (players.length === 0 && !part) {
    return (
      <EmptyState text={t('actions.empty')}>
        <Button onClick={onOpenVideos}>{t('event.toVideos')}</Button>
      </EmptyState>
    )
  }

  const rows: Row[] = players.map((player) => ({
    ...player,
    key: `player:${player.team_id}:${player.number}`,
    label: player.number != null ? `№${player.number}` : t('actions.unknownPlayer'),
    teamId: player.team_id,
  }))
  /** How many, and below it how many of them brought the point. */
  const column = (
    key:
      | 'serves'
      | 'receptions'
      | 'sets'
      | 'digs'
      | 'attacks'
      | 'tips'
      | 'blocks'
      | 'errors'
      | 'points',
    points?: 'aces' | 'attack_points' | 'block_points',
  ): StatsColumn<Row> => ({
    key,
    label: t(`actions.column.${key}`),
    value: (row) => row[key],
    bar: key === 'points',
    render: (row) => (
      <>
        <span className={key === 'points' ? 'font-semibold' : undefined}>{row[key]}</span>
        {points && row[points] > 0 && (
          <span className="block whitespace-nowrap text-xs text-muted-foreground">
            {points === 'aces'
              ? t('actions.acesOf', { count: row.aces })
              : t('actions.pointsOf', {
                  count: row[points],
                  share: formatNumber((row[points] / row[key]) * 100),
                })}
          </span>
        )}
      </>
    ),
  })

  return (
    <div className="mt-4 space-y-4">
      <ScoutLinks eventId={eventId} teams={teams} />
      <ScopeSelect eventId={eventId} value={part} onChange={onPartChange} />
      <Chips
        label={t('shots.view')}
        value={view}
        onChange={onViewChange}
        items={VIEWS.map((value) => ({
          value,
          label: t(`shots.views.${value || 'table'}`),
        }))}
      />
      {view === 'shots' ? (
        <ShotView eventId={eventId} part={part} teams={teams} onWatch={onWatch} />
      ) : view === 'attack' ? (
        <AttackView eventId={eventId} part={part} teams={teams} onShowPlayer={onShowPlayer} />
      ) : view === 'pairs' ? (
        <PairsView eventId={eventId} part={part} teams={teams} onWatch={onWatch} />
      ) : view === 'reception' ? (
        <ReceptionView
          eventId={eventId}
          part={part}
          teams={teams}
          onWatch={onWatch}
          onShowPlayer={onShowPlayer}
        />
      ) : view === 'defence' ? (
        <DefenceView
          eventId={eventId}
          part={part}
          teams={teams}
          onWatch={onWatch}
          onShowPlayer={onShowPlayer}
        />
      ) : players.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('actions.nothingHere')}</p>
      ) : (
        <StatsTable
          rows={rows}
          teams={teams}
          stale={stats.isPlaceholderData}
          onSelect={(row) => row.number != null && onShowPlayer(row.key)}
          columns={[
            column('points'),
            column('serves', 'aces'),
            column('receptions'),
            column('sets'),
            column('digs'),
            column('attacks', 'attack_points'),
            column('tips'),
            column('blocks', 'block_points'),
            column('errors'),
          ]}
          caption={
            <>
              <span className="sm:hidden">{t('players.swipeHint')} </span>
              {t('players.sortHint')} {t('actions.note')}
            </>
          }
        />
      )}
      {view === '' && unknownPoints > 0 && (
        <p className="text-sm text-warning">
          {t('actions.unknownPoints', { count: unknownPoints })}
        </p>
      )}
      {auto > 0 && (
        <p className="text-sm text-muted-foreground">{t('actions.autoCount', { count: auto })}</p>
      )}
    </div>
  )
}

function PairsView({
  eventId,
  part,
  teams,
  onWatch,
}: Pick<ActionsTabProps, 'eventId' | 'part' | 'onWatch'> & { teams: Team[] }) {
  const { t } = useTranslation()
  const data = useShots(eventId, part)
  if (data.isPending) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (data.isError && !data.data) {
    return <ErrorState error={data.error} onRetry={() => void data.refetch()} />
  }
  return (
    <div className={cn(data.isPlaceholderData && 'opacity-50')}>
      <PairsTable shots={data.data?.shots ?? []} teams={teams} onWatch={onWatch} />
    </div>
  )
}

/** To everything known about the opponent; to both teams when neither is the owner's. */
function ScoutLinks({ eventId, teams }: { eventId: string; teams: Team[] }) {
  const { t } = useTranslation()
  const event = useQuery({ queryKey: ['event', eventId], queryFn: () => eventsApi.get(eventId) })
  const playing = teams.filter(
    ({ id }) => id === event.data?.team_a_id || id === event.data?.team_b_id,
  )
  const rivals = playing.filter((team) => !team.is_mine)
  if (rivals.length === 0) {
    return null
  }
  return (
    <div className="flex flex-wrap gap-2">
      {rivals.map((team) => (
        <Link
          key={team.id}
          to={`/teams/${team.id}/scout`}
          className={buttonVariants({ variant: 'outline', size: 'sm' })}
        >
          <Binoculars size={16} aria-hidden />
          {t('scout.title', { team: team.name })}
        </Link>
      ))}
    </div>
  )
}
