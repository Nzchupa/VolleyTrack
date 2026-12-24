import { useTranslation } from 'react-i18next'

import { ErrorState } from '@/components/ErrorState'
import { Card } from '@/components/ui/card'
import { StatsTable, type StatsColumn, type StatsRow } from '@/features/analysis/StatsTable'
import type { Shot, Team } from '@/lib/api'
import { cn } from '@/lib/utils'

import { attacksOf, bySituation, FEW, summariseAttacks, type AttackSummary } from './attacks'
import { Efficiency, Points } from './AttackShare'
import { SituationTable } from './SituationTable'
import { useShots } from './useShots'

type Row = StatsRow &
  AttackSummary & {
    reception: AttackSummary
    counter: AttackSummary
  }

interface AttackViewProps {
  eventId: string
  part: string
  teams: Team[]
  onShowPlayer: (playerKey: string) => void
}

/** How much the attacks of every player and team brought, and in which situation. */
export function AttackView({ eventId, part, teams, onShowPlayer }: AttackViewProps) {
  const { t } = useTranslation()
  const data = useShots(eventId, part)

  if (data.isPending) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (data.isError && !data.data) {
    return <ErrorState error={data.error} onRetry={() => void data.refetch()} />
  }
  const attacks = attacksOf(data.data?.shots ?? [])
  if (attacks.length === 0) {
    return <p className="text-sm text-muted-foreground">{t('shots.none.attack')}</p>
  }

  const byPlayer = new Map<string, Shot[]>()
  for (const shot of attacks) {
    const key = `player:${shot.team_id}:${shot.number}`
    byPlayer.set(key, [...(byPlayer.get(key) ?? []), shot])
  }
  const rows: Row[] = [...byPlayer].map(([key, shots]) => ({
    ...summariseAttacks(shots),
    ...bySituation(shots),
    key,
    label: shots[0].number != null ? `№${shots[0].number}` : t('actions.unknownPlayer'),
    number: shots[0].number,
    teamId: shots[0].team_id,
  }))
  const situation = (key: 'reception' | 'counter'): StatsColumn<Row> => ({
    key,
    label: t(`attacks.column.${key}`),
    hint: t(`attacks.hint.${key}`),
    value: (row) => row[key].efficiency,
    render: (row) => (
      <>
        <Efficiency of={row[key]} />
        {row[key].total > 0 && (
          <span className="block whitespace-nowrap text-xs text-muted-foreground">
            {t('attacks.count', { count: row[key].total })}
          </span>
        )}
      </>
    ),
  })
  const columns: StatsColumn<Row>[] = [
    {
      key: 'efficiency',
      label: t('shots.efficiency'),
      hint: t('shots.efficiencyHint.attack'),
      value: (row) => row.efficiency,
      render: (row) => <Efficiency of={row} />,
    },
    {
      key: 'total',
      label: t('actions.column.attacks'),
      value: (row) => row.total,
      render: (row) => row.total,
      bar: true,
    },
    {
      key: 'points',
      label: t('attacks.points'),
      value: (row) => row.points,
      render: (row) => <Points of={row} />,
    },
    ...(['blocked', 'errors'] as const).map(
      (key): StatsColumn<Row> => ({
        key,
        label: t(`attacks.column.${key}`),
        value: (row) => row[key],
        render: (row) => row[key],
      }),
    ),
    situation('reception'),
    situation('counter'),
  ]
  const active = teams.filter((team) => attacks.some((shot) => shot.team_id === team.id))

  return (
    <div className={cn('space-y-6', data.isPlaceholderData && 'opacity-50')}>
      <StatsTable
        rows={rows}
        teams={teams}
        columns={columns}
        onSelect={(row) => row.number != null && onShowPlayer(row.key)}
        caption={
          <>
            <span className="sm:hidden">{t('players.swipeHint')} </span>
            {t('players.sortHint')} {t('attacks.formula')} {t('attacks.few', { count: FEW })}
          </>
        }
      />
      <section className="space-y-3">
        <h2 className="text-xl font-semibold">{t('attacks.situations')}</h2>
        <div className="grid items-start gap-4 lg:grid-cols-2">
          {active.map((team) => (
            <Card key={team.id} className="min-w-0">
              <h3 className="mb-1 font-semibold">{team.name}</h3>
              <SituationTable attacks={attacks.filter((shot) => shot.team_id === team.id)} />
            </Card>
          ))}
        </div>
        <p className="text-sm text-muted-foreground">{t('attacks.situationsHint')}</p>
      </section>
    </div>
  )
}
