import type { ReactElement, ReactNode } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { BackButton } from '@/components/BackButton'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Select } from '@/components/ui/select'
import { filterEvents, movement, seasonsOf, totals } from '@/features/profile/season'
import { profileApi, type ProfileEvent } from '@/lib/api'
import { oneDecimal, TOOLTIP_STYLE } from '@/lib/charts'
import { durationText, formatDate, formatNumber } from '@/lib/format'

const KINDS = ['match', 'training'] as const

/** One player (team and number) from event to event. */
export default function ProfilePage() {
  const { teamId, number } = useParams<{ teamId: string; number: string }>()
  const { t } = useTranslation()
  // In the address, so that "Назад" from an event finds the same view.
  // DE: In der Adresse, damit „Назад“ aus einem Event dieselbe Ansicht findet.
  const [params, setParams] = useSearchParams()
  const profile = useQuery({
    queryKey: ['profile', teamId, number],
    queryFn: () => profileApi.get(teamId!, Number(number)),
  })

  const all = profile.data?.events ?? []
  const seasons = seasonsOf(all)
  const season = params.get('season') ?? seasons[0] ?? ''
  const kind = params.get('kind') ?? ''
  const events = filterEvents(all, { season, kind })
  const sum = totals(events)
  const outdated = events.filter((event) => event.outdated)
  const set = (key: string, value: string) =>
    setParams(
      (prev) => {
        prev.set(key, value)
        return prev
      },
      { replace: true },
    )

  const kmh = (mps: number) => t('format.kmh', { value: formatNumber(mps * 3.6, 1) })
  const tiles = [
    [t('profile.events'), String(sum.events)],
    [t('players.time'), sum.visibleS > 0 ? durationText(t, sum.visibleS) : '—'],
    [
      t('profile.perMin'),
      sum.distancePerMin === null
        ? '—'
        : t('format.metres', { value: formatNumber(sum.distancePerMin, 1) }),
    ],
    [t('players.maxSpeed'), sum.maxSpeedMps === null ? '—' : kmh(sum.maxSpeedMps)],
    [t('actions.column.points'), sum.points === null ? '—' : String(sum.points)],
    [t('actions.column.errors'), sum.errors === null ? '—' : String(sum.errors)],
  ]
  const data = events.map((event) => ({
    name: event.date ? formatDate(event.date).slice(0, 5) : event.title.slice(0, 12),
    title: [event.title, event.date && formatDate(event.date)].filter(Boolean).join(' · '),
    perMin: movement(event)?.distance_per_min,
    speed: movement(event) ? movement(event)!.max_speed_mps * 3.6 : undefined,
    points: event.actions?.points,
    errors: event.actions?.errors,
  }))
  const moved = data.some((row) => row.perMin !== undefined)
  const tagged = data.some((row) => row.points !== undefined)

  return (
    <div>
      <BackButton fallback="/teams" />
      <h1 className="text-2xl font-bold md:text-3xl">
        {profile.data ? `№${number} · ${profile.data.team}` : `№${number}`}
      </h1>

      {profile.isPending ? (
        <p className="mt-4 text-muted-foreground">{t('common.loading')}</p>
      ) : profile.isError ? (
        <ErrorState error={profile.error} onRetry={() => void profile.refetch()} />
      ) : all.length === 0 ? (
        <EmptyState text={t('profile.empty')}>
          <Link to="/" className={buttonVariants()}>
            {t('pages.queue.toEvents')}
          </Link>
        </EmptyState>
      ) : (
        <div className="mt-4 space-y-4">
          <div className="flex flex-wrap gap-3">
            <Select
              className="w-44"
              aria-label={t('profile.season')}
              value={season}
              onChange={(event) => set('season', event.target.value)}
            >
              {seasons.map((value) => (
                <option key={value} value={value}>
                  {t('profile.seasonOf', { years: value })}
                </option>
              ))}
              <option value="">{t('profile.allTime')}</option>
            </Select>
            <Select
              className="w-52"
              aria-label={t('profile.kind')}
              value={kind}
              onChange={(event) => set('kind', event.target.value)}
            >
              <option value="">{t('profile.allKinds')}</option>
              {KINDS.map((value) => (
                <option key={value} value={value}>
                  {t(`profile.kinds.${value}`)}
                </option>
              ))}
            </Select>
          </div>

          <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            {tiles.map(([label, value]) => (
              <Card key={label}>
                <dt className="text-sm text-muted-foreground">{label}</dt>
                <dd className="mt-1 font-display text-2xl font-semibold">{value}</dd>
              </Card>
            ))}
          </dl>

          {outdated.length > 0 && (
            <p className="rounded-lg border border-border bg-card p-3 text-sm">
              {t('profile.outdated', {
                titles: outdated.map((event) => `«${event.title}»`).join(', '),
              })}
            </p>
          )}

          <div className="grid gap-4 xl:grid-cols-2">
            {moved && (
              <>
                <ChartCard title={t('profile.perMinChart')}>
                  <LineChart data={data} margin={{ left: -12, right: 12, top: 8 }}>
                    {axes(data)}
                    <Line
                      type="linear"
                      dataKey="perMin"
                      name={t('profile.perMin')}
                      stroke="var(--chart-1)"
                      strokeWidth={2}
                      dot={{ r: 4, fill: 'var(--chart-1)' }}
                      connectNulls
                    />
                  </LineChart>
                </ChartCard>
                <ChartCard title={t('profile.speedChart')}>
                  <LineChart data={data} margin={{ left: -12, right: 12, top: 8 }}>
                    {axes(data)}
                    <Line
                      type="linear"
                      dataKey="speed"
                      name={t('compare.speedSeries')}
                      stroke="var(--chart-3)"
                      strokeWidth={2}
                      dot={{ r: 4, fill: 'var(--chart-3)' }}
                      connectNulls
                    />
                  </LineChart>
                </ChartCard>
              </>
            )}
            {tagged && (
              <ChartCard title={t('profile.actionsChart')}>
                <BarChart data={data} margin={{ left: -12, right: 12, top: 8 }} barGap={2}>
                  {axes(data, false)}
                  <Legend
                    formatter={(value: string) => <span className="text-foreground">{value}</span>}
                  />
                  <Bar
                    dataKey="points"
                    name={t('actions.column.points')}
                    fill="var(--chart-1)"
                    maxBarSize={24}
                    radius={[4, 4, 0, 0]}
                  />
                  <Bar
                    dataKey="errors"
                    name={t('actions.column.errors')}
                    fill="var(--chart-4)"
                    maxBarSize={24}
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ChartCard>
            )}
          </div>

          {events.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('profile.nothingHere')}</p>
          ) : (
            <EventTable events={events} kmh={kmh} />
          )}
        </div>
      )}
    </div>
  )
}

/** Grid, axes and tooltip; the tooltip names the event in full. */
function axes(data: { title: string }[], decimals = true) {
  return (
    <>
      <CartesianGrid vertical={false} stroke="var(--border)" />
      <XAxis dataKey="name" stroke="var(--text-muted)" tickLine={false} fontSize={12} />
      <YAxis
        stroke="var(--text-muted)"
        tickLine={false}
        axisLine={false}
        fontSize={12}
        allowDecimals={decimals}
        domain={[0, 'auto']}
      />
      <Tooltip
        {...TOOLTIP_STYLE}
        formatter={decimals ? oneDecimal : undefined}
        labelFormatter={(label, payload) =>
          (payload?.[0]?.payload as (typeof data)[number] | undefined)?.title ?? label
        }
      />
    </>
  )
}

function ChartCard({ title, children }: { title: ReactNode; children: ReactElement }) {
  return (
    <Card className="min-w-0">
      <h2 className="mb-3 font-semibold">{title}</h2>
      <ResponsiveContainer width="100%" height={220}>
        {children}
      </ResponsiveContainer>
    </Card>
  )
}

function EventTable({ events, kmh }: { events: ProfileEvent[]; kmh: (mps: number) => string }) {
  const { t } = useTranslation()
  const columns = [
    t('profile.event'),
    t('players.time'),
    t('players.distance'),
    t('profile.perMin'),
    t('players.maxSpeed'),
    t('actions.column.serves'),
    t('actions.column.receptions'),
    t('actions.column.attacks'),
    t('actions.column.blocks'),
    t('actions.column.points'),
    t('actions.column.errors'),
  ]
  return (
    <div className="overflow-x-auto">
      <table className="table-cards w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground">
            {columns.map((column) => (
              <th key={column} className="p-2">
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {[...events].reverse().map((event) => {
            const stats = movement(event)
            const actions = event.actions
            const cells = [
              stats && t('format.minutes', { minutes: formatNumber(stats.visible_s / 60, 1) }),
              stats && t('format.metres', { value: formatNumber(stats.distance_m) }),
              stats && t('format.metres', { value: formatNumber(stats.distance_per_min, 1) }),
              stats && kmh(stats.max_speed_mps),
              actions?.serves,
              actions?.receptions,
              actions?.attacks,
              actions?.blocks,
              actions?.points,
              actions?.errors,
            ]
            return (
              <tr key={event.event_id} className="border-b border-border">
                <td className="p-2" data-label={columns[0]}>
                  <Link
                    to={`/events/${event.event_id}?tab=players`}
                    className="rounded text-right font-medium underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:text-left"
                  >
                    {event.title}
                    <span className="block text-xs font-normal text-muted-foreground">
                      {[event.date && formatDate(event.date), event.opponent]
                        .filter(Boolean)
                        .join(' · ')}
                    </span>
                  </Link>
                </td>
                {cells.map((cell, index) => (
                  <td key={index} className="p-2 tabular-nums" data-label={columns[index + 1]}>
                    {cell ?? '—'}
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
