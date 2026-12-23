import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { parseScope } from '@/features/analysis/scope'
import { ScopeSelect } from '@/features/analysis/ScopeSelect'
import { actionsApi, teamsApi } from '@/lib/api'
import { formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

interface ActionsTabProps {
  eventId: string
  /** Set or rally shown, as in the address (see scope.ts). */
  part: string
  onPartChange: (part: string) => void
  onOpenVideos: () => void
}

/** Numbers per player from the actions found by the program and tagged by hand. */
export function ActionsTab({ eventId, part, onPartChange, onOpenVideos }: ActionsTabProps) {
  const { t } = useTranslation()
  const stats = useQuery({
    queryKey: ['event-actions', eventId, part],
    queryFn: () => actionsApi.event(eventId, parseScope(part)),
    placeholderData: keepPreviousData,
  })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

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

  /** "12 · 5 очок (42 %)": how many, and how many of them won the point. */
  const withPoints = (count: number, points: number) =>
    points > 0
      ? t('actions.withPoints', {
          total: count,
          count: points,
          share: formatNumber((points / count) * 100),
        })
      : String(count)
  const columns = [
    'serves',
    'receptions',
    'sets',
    'digs',
    'attacks',
    'tips',
    'blocks',
    'errors',
    'points',
  ] as const

  return (
    <div className="mt-4 space-y-3">
      <ScopeSelect eventId={eventId} value={part} onChange={onPartChange} />
      {players.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t('actions.nothingHere')}</p>
      ) : (
        <table
          className={cn('table-cards w-full text-sm', stats.isPlaceholderData && 'opacity-50')}
          aria-busy={stats.isPlaceholderData}
        >
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground">
              <th className="p-2">{t('actions.player')}</th>
              <th className="p-2">{t('players.team')}</th>
              {columns.map((column) => (
                <th key={column} className="p-2">
                  {t(`actions.column.${column}`)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {players.map((player) => {
              const cells = {
                serves:
                  player.aces > 0
                    ? t('actions.withAces', { total: player.serves, count: player.aces })
                    : player.serves,
                receptions: player.receptions,
                sets: player.sets,
                digs: player.digs,
                tips: player.tips,
                attacks: withPoints(player.attacks, player.attack_points),
                blocks: withPoints(player.blocks, player.block_points),
                errors: player.errors,
                points: player.points,
              }
              return (
                <tr key={`${player.team_id}:${player.number}`} className="border-b border-border">
                  <td className="p-2 font-medium" data-label={t('actions.player')}>
                    {player.number != null ? `№${player.number}` : t('actions.unknownPlayer')}
                  </td>
                  <td className="p-2" data-label={t('players.team')}>
                    {teams.data?.find((team) => team.id === player.team_id)?.name ?? '—'}
                  </td>
                  {columns.map((column) => (
                    <td
                      key={column}
                      className={cn('p-2 tabular-nums', column === 'points' && 'font-semibold')}
                      data-label={t(`actions.column.${column}`)}
                    >
                      {cells[column]}
                    </td>
                  ))}
                </tr>
              )
            })}
          </tbody>
        </table>
      )}
      {unknownPoints > 0 && (
        <p className="text-sm text-warning">{t('actions.unknownPoints', { count: unknownPoints })}</p>
      )}
      {auto > 0 && (
        <p className="text-sm text-muted-foreground">{t('actions.autoCount', { count: auto })}</p>
      )}
      <p className="text-sm text-muted-foreground">{t('actions.note')}</p>
    </div>
  )
}
