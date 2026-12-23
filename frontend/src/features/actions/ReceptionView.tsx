import { useState } from 'react'

import { useTranslation } from 'react-i18next'

import { ErrorState } from '@/components/ErrorState'
import { StatsTable, type StatsColumn, type StatsRow } from '@/features/analysis/StatsTable'
import type { Reception, Team } from '@/lib/api'
import { formatClock, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

import { CourtDiagram } from './CourtDiagram'
import { MomentList } from './MomentList'
import { pick } from './pick'
import { inside, watchFrom } from './place'
import { summarise, type ReceptionSummary } from './receptions'
import { TeamPlayerFilter } from './TeamPlayerFilter'
import { isUnsure, useShots } from './useShots'

const QUALITIES = [3, 2, 1, 0] as const
type Quality = (typeof QUALITIES)[number]

const COLOR: Record<Quality, string> = {
  3: 'var(--accent-text)',
  2: 'var(--info)',
  1: 'var(--warning)',
  0: 'var(--danger)',
}

const VIEW = [-3, 11] as const

type Row = StatsRow & ReceptionSummary

interface ReceptionViewProps {
  eventId: string
  part: string
  teams: Team[]
  onWatch: (videoId: string, time: number) => void
  onShowPlayer: (playerKey: string) => void
}

/** How well the first ball after a serve got to the setter. */
export function ReceptionView({
  eventId,
  part,
  teams,
  onWatch,
  onShowPlayer,
}: ReceptionViewProps) {
  const { t } = useTranslation()
  const data = useShots(eventId, part)
  const [team, setTeam] = useState('')
  const [player, setPlayer] = useState('')

  if (data.isPending) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (data.isError && !data.data) {
    return <ErrorState error={data.error} onRetry={() => void data.refetch()} />
  }
  const { receptions, target } = data.data!
  if (receptions.length === 0) {
    return <p className="text-sm text-muted-foreground">{t('reception.none')}</p>
  }
  const picked = pick(receptions, teams, team, player)
  const summary = summarise(picked.shown)
  const drawn = picked.shown.filter((item) => item.quality !== null && (item.to ?? item.from))
  const percent = (value: number | null) =>
    value === null ? '—' : t('format.percent', { value: formatNumber(value * 100) })
  const average = (value: number | null) => (value === null ? '—' : formatNumber(value, 1))

  const byPlayer = new Map<string, Reception[]>()
  for (const item of receptions) {
    const key = `player:${item.team_id}:${item.number}`
    byPlayer.set(key, [...(byPlayer.get(key) ?? []), item])
  }
  const rows: Row[] = [...byPlayer].map(([key, items]) => ({
    ...summarise(items),
    key,
    label: items[0].number != null ? `№${items[0].number}` : t('actions.unknownPlayer'),
    number: items[0].number,
    teamId: items[0].team_id,
  }))
  const columns: StatsColumn<Row>[] = [
    {
      key: 'average',
      label: t('reception.average'),
      hint: t('reception.averageHint'),
      value: (row) => row.average,
      render: (row) => <span className="font-semibold">{average(row.average)}</span>,
      bar: true,
    },
    {
      key: 'positive',
      label: t('reception.positive'),
      hint: t('reception.positiveHint'),
      value: (row) => row.positive,
      render: (row) => percent(row.positive),
    },
    {
      key: 'rated',
      label: t('reception.rated'),
      value: (row) => row.rated,
      render: (row) => t('reception.of', { rated: row.rated, total: row.total }),
    },
    ...QUALITIES.map(
      (quality): StatsColumn<Row> => ({
        key: `q${quality}`,
        label: t(`reception.quality.${quality}`),
        value: (row) => row.counts[quality],
        render: (row) => row.counts[quality],
      }),
    ),
  ]

  const describe = (item: Reception) => (
    <>
      <Badge quality={item.quality} />
      {item.quality === null
        ? t('reception.notRated')
        : t(`reception.quality.${item.quality}`)}
      {isUnsure(item) && (
        <span className="text-muted-foreground">{t('actions.autoUnsure')}</span>
      )}
    </>
  )

  return (
    <div className={cn('space-y-4', data.isPlaceholderData && 'opacity-50')}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <TeamPlayerFilter
          teams={picked.active}
          teamId={picked.teamId}
          onTeamChange={setTeam}
          numbers={picked.numbers}
          number={picked.number}
          onNumberChange={setPlayer}
        />
      </div>
      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
        <CourtDiagram
          label={t('reception.map', { count: drawn.length })}
          from={VIEW[0]}
          to={VIEW[1]}
        >
          <clipPath id="own-half">
            <rect x={0} y={-9} width={9} height={9} />
          </clipPath>
          <g clipPath="url(#own-half)">
            {[target.good_m, target.perfect_m].map((radius) => (
              <circle
                key={radius}
                cx={target.x_m}
                cy={-target.y_m}
                r={radius}
                fill="var(--accent)"
                fillOpacity={0.14}
                stroke="var(--accent)"
                strokeWidth={0.05}
                strokeDasharray="0.2 0.15"
              />
            ))}
          </g>
          {drawn.map((item) => {
            const end = inside((item.to ?? item.from)!, ...VIEW)
            const start = item.from && inside(item.from, ...VIEW)
            const color = COLOR[item.quality!]
            return (
              <g
                key={item.id}
                className="group cursor-pointer"
                onClick={() => onWatch(item.video_id, watchFrom(item))}
              >
                <title>
                  {[
                    item.number != null ? `№${item.number}` : t('shots.unknownPlayer'),
                    t(`reception.quality.${item.quality!}`),
                    formatClock(item.t_s),
                  ].join(' · ')}
                </title>
                {start && (
                  <line
                    x1={start.x}
                    y1={start.y}
                    x2={end.x}
                    y2={end.y}
                    stroke={color}
                    strokeWidth={0.05}
                    strokeDasharray={isUnsure(item) ? '0.3 0.2' : undefined}
                    className="opacity-60 group-hover:opacity-100"
                  />
                )}
                <circle
                  cx={end.x}
                  cy={end.y}
                  r={0.36}
                  fill={color}
                  stroke="var(--court-floor)"
                  strokeWidth={0.06}
                />
                <text
                  x={end.x}
                  y={end.y + 0.18}
                  textAnchor="middle"
                  fontSize={0.5}
                  fontWeight={700}
                  fill="var(--bg)"
                >
                  {item.quality}
                </text>
              </g>
            )
          })}
        </CourtDiagram>
        <div className="space-y-4">
          <dl className="flex flex-wrap gap-x-8 gap-y-3">
            {(
              [
                ['average', average(summary.average), 'reception.averageHint'],
                ['positive', percent(summary.positive), 'reception.positiveHint'],
                ['rated', t('reception.of', { rated: summary.rated, total: summary.total }), null],
              ] as const
            ).map(([key, value, hint]) => (
              <div key={key}>
                <dt className="text-xs text-muted-foreground">{t(`reception.${key}`)}</dt>
                <dd className="font-display text-3xl font-semibold tabular-nums">{value}</dd>
                {hint && <dd className="text-xs text-muted-foreground">{t(hint)}</dd>}
              </div>
            ))}
          </dl>
          <MomentList items={picked.shown} describe={describe} onWatch={onWatch} />
          <p className="text-sm text-muted-foreground">
            {[
              t('reception.note', {
                perfect: formatNumber(target.perfect_m),
                good: formatNumber(target.good_m, 1),
              }),
              summary.total > summary.rated &&
                t('reception.unrated', { count: summary.total - summary.rated }),
              t('shots.estimate'),
            ]
              .filter(Boolean)
              .join(' ')}
          </p>
        </div>
      </div>
      <StatsTable
        rows={rows}
        teams={teams}
        columns={columns}
        onSelect={(row) => row.number != null && onShowPlayer(row.key)}
        caption={
          <>
            <span className="sm:hidden">{t('players.swipeHint')} </span>
            {t('players.sortHint')}
          </>
        }
      />
    </div>
  )
}

function Badge({ quality }: { quality: Reception['quality'] }) {
  return (
    <span
      aria-hidden
      className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-xs font-bold"
      style={
        quality === null
          ? { border: '1px solid var(--control-border)' }
          : { backgroundColor: COLOR[quality], color: 'var(--bg)' }
      }
    >
      {quality ?? '?'}
    </span>
  )
}
