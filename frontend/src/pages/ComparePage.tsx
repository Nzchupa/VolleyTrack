import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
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

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { compareApi, eventsApi } from '@/lib/api'

const ZONE_KEYS = ['1', '2', '3', '4', '5', '6']
const SERIES_COLORS = Array.from({ length: 8 }, (_, index) => `var(--chart-${index + 1})`)

// Recharts paints its own white box, unreadable in the dark theme.
// DE: Recharts malt sonst einen weißen Kasten, im dunklen Thema unlesbar.
const TOOLTIP_STYLE = {
  contentStyle: {
    background: 'var(--surface-2)',
    border: '1px solid var(--border)',
    borderRadius: 8,
  },
  labelStyle: { color: 'var(--text)' },
  itemStyle: { color: 'var(--text)' },
  cursor: { fill: 'var(--court-invisible)', stroke: 'var(--border)' },
}

// Names in the page's text colour, not in the series colour, which is too light to read.
// DE: Namen in der Textfarbe, nicht in der oft zu hellen Farbe der Reihe.
const legendText = (value: string) => <span className="text-foreground">{value}</span>

export default function ComparePage() {
  const { t } = useTranslation()
  const [selected, setSelected] = useState<string[]>([])

  const events = useQuery({ queryKey: ['events'], queryFn: () => eventsApi.list() })
  const compare = useQuery({
    queryKey: ['compare', selected],
    queryFn: () => compareApi.get(selected),
    enabled: selected.length >= 2,
  })

  function toggle(id: string) {
    setSelected((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]))
  }

  const players = compare.data?.players ?? []
  const lineData = (compare.data?.events ?? []).map((event) => {
    const row: Record<string, string | number> = { name: event.title }
    for (const player of players) {
      // Did not play in this event: no point on the line, not zero metres.
      // DE: In diesem Event nicht gespielt: kein Punkt statt null Meter.
      const played = player.per_event[event.id]
      if (played) {
        row[player.key] = played.distance_per_min
      }
    }
    return row
  })
  const speedData = players.map((player) => ({
    name: player.label,
    speed: Math.round(player.max_speed_mps * 3.6 * 10) / 10,
  }))
  const zoneData = players.map((player) => {
    const row: Record<string, string | number> = { name: player.label }
    for (const zone of ZONE_KEYS) {
      row[`z${zone}`] = Math.round((player.zones_pct[zone] ?? 0) * 100)
    }
    return row
  })

  return (
    <div>
      <h1 className="text-2xl font-bold md:text-3xl">{t('pages.compare.title')}</h1>

      <div className="mt-4 flex flex-wrap gap-2">
        {events.data?.map((event) => (
          <button
            key={event.id}
            type="button"
            onClick={() => toggle(event.id)}
            className={
              selected.includes(event.id)
                ? 'rounded-full bg-primary px-3 py-1 text-sm text-primary-foreground'
                : 'rounded-full bg-secondary px-3 py-1 text-sm'
            }
          >
            {event.title}
          </button>
        ))}
      </div>

      {events.isPending && <p className="text-muted-foreground">{t('common.loading')}</p>}
      {events.isError && (
        <ErrorState error={events.error} onRetry={() => void events.refetch()} />
      )}

      {selected.length < 2 ? (
        events.data && events.data.length < 2 ? (
          <EmptyState text={t('pages.compare.needTwo')}>
            <Link to="/" className={buttonVariants()}>
              {t('pages.queue.toEvents')}
            </Link>
          </EmptyState>
        ) : (
          <EmptyState text={t('pages.compare.empty')} />
        )
      ) : compare.isError ? (
        <ErrorState error={compare.error} onRetry={() => void compare.refetch()} />
      ) : compare.isPending ? (
        <p className="mt-6 text-muted-foreground">{t('common.loading')}</p>
      ) : players.length === 0 ? (
        <EmptyState text={t('pages.compare.noPlayers')}>
          <Link to={`/events/${selected[0]}`} className={buttonVariants()}>
            {t('pages.compare.openEvent')}
          </Link>
        </EmptyState>
      ) : (
        <div className="mt-6 space-y-4">
          <Card>
            <h2 className="mb-3 font-semibold">{t('compare.distancePerMin')}</h2>
            <ResponsiveContainer width="100%" height={240}>
              <LineChart data={lineData}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis dataKey="name" stroke="var(--text-muted)" />
                <YAxis stroke="var(--text-muted)" />
                <Tooltip {...TOOLTIP_STYLE} />
                <Legend formatter={legendText} />
                {players.map((player, index) => (
                  <Line
                    key={player.key}
                    type="monotone"
                    dataKey={player.key}
                    name={player.label}
                    stroke={SERIES_COLORS[index % SERIES_COLORS.length]}
                    strokeWidth={2}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </Card>

          <Card>
            <h2 className="mb-3 font-semibold">{t('compare.maxSpeed')}</h2>
            <ResponsiveContainer width="100%" height={200}>
              <BarChart data={speedData}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis dataKey="name" stroke="var(--text-muted)" />
                <YAxis stroke="var(--text-muted)" />
                <Tooltip {...TOOLTIP_STYLE} />
                <Bar
                  dataKey="speed"
                  name={t('compare.speedSeries')}
                  fill="var(--accent)"
                  maxBarSize={48}
                />
              </BarChart>
            </ResponsiveContainer>
          </Card>

          <Card>
            <h2 className="mb-3 font-semibold">{t('compare.zones')}</h2>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={zoneData}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis dataKey="name" stroke="var(--text-muted)" />
                <YAxis stroke="var(--text-muted)" />
                <Tooltip {...TOOLTIP_STYLE} />
                <Legend formatter={legendText} />
                {ZONE_KEYS.map((zone, index) => (
                  <Bar
                    key={zone}
                    dataKey={`z${zone}`}
                    name={t('compare.zone', { zone })}
                    stroke="var(--surface)"
                    maxBarSize={48}
                    stackId="zones"
                    fill={SERIES_COLORS[index % SERIES_COLORS.length]}
                  />
                ))}
              </BarChart>
            </ResponsiveContainer>
          </Card>
        </div>
      )}
    </div>
  )
}
