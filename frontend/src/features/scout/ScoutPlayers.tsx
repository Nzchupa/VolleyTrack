import type { ReactNode } from 'react'

import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

import {
  attacksOf,
  FEW,
  isServe,
  mostOf,
  summariseAttacks,
  type AttackSummary,
} from '@/features/actions/attacks'
import { Efficiency } from '@/features/actions/AttackShare'
import { summarise, type ReceptionSummary } from '@/features/actions/receptions'
import { StatsTable, type StatsColumn, type StatsRow } from '@/features/analysis/StatsTable'
import type { Reception, Shot, Team } from '@/lib/api'
import { formatNumber } from '@/lib/format'

interface Row extends StatsRow {
  attack: AttackSummary
  attackZone: number | null
  serves: number
  aces: number
  serveZone: number | null
  reception: ReceptionSummary
}

interface ScoutPlayersProps {
  team: Team
  shots: Shot[]
  receptions: Reception[]
}

/** What every player of the team does most, and how well. */
export function ScoutPlayers({ team, shots, receptions }: ScoutPlayersProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const numbers = [...new Set([...shots, ...receptions].map((item) => item.number))]
  const zoneOf = (of: Shot[]) => {
    const most = mostOf(of.map((shot) => shot.zone))
    return most && most.of >= FEW ? most.value : null
  }
  const rows: Row[] = numbers.map((number) => {
    const own = shots.filter((shot) => shot.number === number)
    const attacks = attacksOf(own)
    const serves = own.filter(isServe)
    return {
      key: String(number),
      label: number !== null ? `№${number}` : t('actions.unknownPlayer'),
      number,
      teamId: team.id,
      attack: summariseAttacks(attacks),
      attackZone: zoneOf(attacks),
      serves: serves.length,
      aces: serves.filter((shot) => shot.kind === 'ace').length,
      serveZone: zoneOf(serves),
      reception: summarise(receptions.filter((item) => item.number === number)),
    }
  })
  const total = attacksOf(shots).length
  const small = (text: ReactNode) => (
    <span className="block whitespace-nowrap text-xs text-muted-foreground">{text}</span>
  )
  const zone = (key: 'attackZone' | 'serveZone'): StatsColumn<Row> => ({
    key,
    label: t(`scout.column.${key}`),
    hint: t('scout.zoneHint'),
    value: (row) => row[key],
    render: (row) => row[key] ?? '—',
  })
  const columns: StatsColumn<Row>[] = [
    {
      key: 'attacks',
      label: t('actions.column.attacks'),
      value: (row) => row.attack.total,
      render: (row) => (
        <>
          {row.attack.total}
          {row.attack.total > 0 &&
            small(t('format.percent', { value: formatNumber((row.attack.total / total) * 100) }))}
        </>
      ),
      bar: true,
    },
    {
      key: 'efficiency',
      label: t('shots.efficiency'),
      hint: t('shots.efficiencyHint.attack'),
      value: (row) => row.attack.efficiency,
      render: (row) => <Efficiency of={row.attack} />,
    },
    zone('attackZone'),
    {
      key: 'serves',
      label: t('actions.column.serves'),
      value: (row) => row.serves,
      render: (row) => (
        <>
          {row.serves}
          {row.aces > 0 && small(t('actions.acesOf', { count: row.aces }))}
        </>
      ),
    },
    zone('serveZone'),
    {
      key: 'reception',
      label: t('scout.column.reception'),
      hint: t('reception.averageHint'),
      value: (row) => row.reception.average,
      render: ({ reception }) =>
        reception.average === null ? (
          '—'
        ) : (
          <>
            <span className={reception.rated < FEW ? 'text-muted-foreground' : 'font-semibold'}>
              {formatNumber(reception.average, 1)}
            </span>
            {small(t('scout.receptions', { count: reception.rated }))}
          </>
        ),
    },
  ]
  return (
    <StatsTable
      rows={rows}
      teams={[team]}
      columns={columns}
      onSelect={(row) =>
        row.number !== null && navigate(`/teams/${team.id}/players/${row.number}`)
      }
      caption={
        <>
          <span className="sm:hidden">{t('players.swipeHint')} </span>
          {t('players.sortHint')} {t('scout.playersHint')} {t('scout.few', { count: FEW })}
        </>
      }
    />
  )
}
