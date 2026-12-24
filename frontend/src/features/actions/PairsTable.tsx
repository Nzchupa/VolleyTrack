import { useState } from 'react'

import { useTranslation } from 'react-i18next'

import { StatsTable, type StatsColumn, type StatsRow } from '@/features/analysis/StatsTable'
import type { Shot, Team } from '@/lib/api'

import { attacksOf, FEW, pairsOf, type Pair } from './attacks'
import { Efficiency, Points } from './AttackShare'
import { MomentList } from './MomentList'

type Row = StatsRow & Pair

interface PairsTableProps {
  shots: Shot[]
  teams: Team[]
  onWatch: (videoId: string, time: number) => void
}

/** Who sets for whom and what comes of it; a pair opens its attacks. */
export function PairsTable({ shots, teams, onWatch }: PairsTableProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState<string | null>(null)
  const attacks = attacksOf(shots)
  const pairs = pairsOf(attacks)
  if (pairs.length === 0) {
    return <p className="text-sm text-muted-foreground">{t('pairs.none')}</p>
  }

  const name = (number: number | null) => (number != null ? `№${number}` : '?')
  // Unsorted, a table goes by number: here that is the place in the list, most used first.
  // DE: Unsortiert gilt die Nummer: hier der Platz in der Liste, häufigste zuerst.
  const rows: Row[] = pairs.map((pair, index) => ({
    ...pair,
    number: index,
    label: `${name(pair.setter)} → ${name(pair.attacker)}`,
  }))
  const ofSetter = (row: Row) =>
    pairs
      .filter((pair) => pair.teamId === row.teamId && pair.setter === row.setter)
      .reduce((sum, pair) => sum + pair.total, 0)
  const columns: StatsColumn<Row>[] = [
    {
      key: 'total',
      label: t('actions.column.attacks'),
      value: (row) => row.total,
      render: (row) => row.total,
      bar: true,
    },
    {
      key: 'share',
      label: t('pairs.share'),
      hint: t('pairs.shareHint'),
      value: (row) => row.total / ofSetter(row),
      render: (row) =>
        t('format.percent', { value: Math.round((row.total / ofSetter(row)) * 100) }),
    },
    {
      key: 'points',
      label: t('attacks.points'),
      value: (row) => row.points,
      render: (row) => <Points of={row} />,
    },
    {
      key: 'efficiency',
      label: t('shots.efficiency'),
      hint: t('shots.efficiencyHint.attack'),
      value: (row) => row.efficiency,
      render: (row) => <Efficiency of={row} />,
    },
  ]
  const selected = rows.find((row) => row.key === open)
  const withoutSet = attacks.filter((shot) => !shot.setter).length

  return (
    <StatsTable
      heading={t('pairs.pair')}
      rows={rows}
      teams={teams}
      columns={columns}
      selectedKey={selected?.key ?? null}
      onSelect={(row) => setOpen(row.key === open ? null : row.key)}
      details={
        selected && (
          <MomentList
            items={selected.shots}
            describe={(shot) => (
              <>
                {t(`actions.kind.${shot.kind}`)}
                <span className="text-muted-foreground">{t(`shots.result.${shot.result}`)}</span>
              </>
            )}
            onWatch={onWatch}
          />
        )
      }
      caption={[
        t('pairs.hint'),
        withoutSet > 0 && t('pairs.withoutSet', { count: withoutSet, total: attacks.length }),
        t('attacks.few', { count: FEW }),
      ]
        .filter(Boolean)
        .join(' ')}
    />
  )
}
