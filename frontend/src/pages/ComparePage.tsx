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
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { firstSlots, MAX_PLAYERS, toggleSlot, type Slots } from '@/features/compare/slots'
import { compareApi, eventsApi, teamsApi } from '@/lib/api'
import { formatDate, formatNumber } from '@/lib/format'

const ZONE_KEYS = ['1', '2', '3', '4', '5', '6']
const SERIES_COLORS = Array.from({ length: MAX_PLAYERS }, (_, index) => `var(--chart-${index + 1})`)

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

// Long titles pushed the first label off the chart; the tooltip has them in full.
// DE: Lange Titel schoben die erste Beschriftung aus dem Diagramm; der Tooltip zeigt sie ganz.
const shortTitle = (value: string) => (value.length > 14 ? `${value.slice(0, 13)}…` : value)
const oneDecimal = (value: number | string) => formatNumber(Number(value), 1)

export default function ComparePage() {
  const { t } = useTranslation()
  const [selected, setSelected] = useState<string[]>([])

  const events = useQuery({ queryKey: ['events'], queryFn: () => eventsApi.list() })
  const compare = useQuery({
    queryKey: ['compare', selected],
    queryFn: () => compareApi.get(selected),
    enabled: selected.length >= 2,
  })

  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  // null: nobody chose yet, so the own team and its first players are shown.
  // DE: null: noch nichts gewählt, also das eigene Team mit den ersten Spielern.
  const [teamChoice, setTeamChoice] = useState<string | null>(null)
  const [slotChoice, setSlotChoice] = useState<Slots | null>(null)

  function toggle(id: string) {
    setSelected((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]))
  }

  const allPlayers = compare.data?.players ?? []
  const teamIds = [...new Set(allPlayers.map((player) => player.team_id))]
  const playerTeams = (teams.data ?? []).filter((team) => teamIds.includes(team.id))
  const teamId = teamChoice ?? playerTeams.find((team) => team.is_mine)?.id ?? ''
  const candidates = allPlayers
    .filter((player) => !teamId || player.team_id === teamId)
    .sort((a, b) => (a.number ?? 0) - (b.number ?? 0))
  const slots = slotChoice ?? firstSlots(candidates.map((player) => player.key))
  const colorOf = (key: string) => SERIES_COLORS[slots.indexOf(key)]
  const players = candidates.filter((player) => slots.includes(player.key))
  // Two teams share numbers, so the team is named where both are shown.
  // DE: Zwei Teams teilen Nummern; das Team steht dabei, wenn beide zu sehen sind.
  const nameOf = (player: (typeof allPlayers)[number]) => {
    const team = !teamId && playerTeams.find((item) => item.id === player.team_id)
    return team ? `${player.label} ${team.name}` : player.label
  }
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
    name: nameOf(player),
    speed: Math.round(player.max_speed_mps * 3.6 * 10) / 10,
  }))
  const zoneData = players.map((player) => {
    const row: Record<string, string | number> = { name: nameOf(player) }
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
            aria-pressed={selected.includes(event.id)}
            className={
              selected.includes(event.id)
                ? 'min-h-11 rounded-full bg-primary px-3 py-1 text-left text-sm text-primary-foreground lg:min-h-0'
                : 'min-h-11 rounded-full bg-secondary px-3 py-1 text-left text-sm lg:min-h-0'
            }
          >
            {event.title}
            {event.date && ` · ${formatDate(event.date)}`}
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
      ) : allPlayers.length === 0 ? (
        <EmptyState text={t('pages.compare.noPlayers')}>
          <Link to={`/events/${selected[0]}`} className={buttonVariants()}>
            {t('pages.compare.openEvent')}
          </Link>
        </EmptyState>
      ) : (
        <div className="mt-6 space-y-4">
          <div className="space-y-3">
            {playerTeams.length > 1 && (
              <div className="flex flex-wrap items-center gap-2">
                <Label htmlFor="compare-team">{t('players.team')}</Label>
                <Select
                  id="compare-team"
                  className="w-56"
                  value={teamId}
                  onChange={(event) => {
                    setTeamChoice(event.target.value)
                    setSlotChoice(null)
                  }}
                >
                  <option value="">{t('compare.allTeams')}</option>
                  {playerTeams.map((team) => (
                    <option key={team.id} value={team.id}>
                      {team.name}
                    </option>
                  ))}
                </Select>
              </div>
            )}
            <div className="flex flex-wrap gap-2" role="group" aria-label={t('compare.players')}>
              {candidates.map((player) => {
                const on = slots.includes(player.key)
                return (
                  <button
                    key={player.key}
                    type="button"
                    aria-pressed={on}
                    disabled={!on && players.length >= MAX_PLAYERS}
                    onClick={() => setSlotChoice(toggleSlot(slots, player.key))}
                    className="inline-flex min-h-11 items-center gap-2 rounded-full border border-input px-3 text-sm aria-pressed:bg-secondary disabled:opacity-50 lg:min-h-8"
                  >
                    <span
                      aria-hidden
                      className="h-3 w-3 rounded-full border border-input"
                      style={on ? { backgroundColor: colorOf(player.key) } : undefined}
                    />
                    {nameOf(player)}
                  </button>
                )
              })}
            </div>
            {candidates.length > MAX_PLAYERS && (
              <p className="text-sm text-muted-foreground">
                {t('compare.limit', { count: MAX_PLAYERS })}
              </p>
            )}
          </div>
          <Card>
            <h2 className="mb-3 font-semibold">{t('compare.distancePerMin')}</h2>
            <ResponsiveContainer width="100%" height={240}>
              <LineChart data={lineData}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis
                  dataKey="name"
                  stroke="var(--text-muted)"
                  interval={0}
                  tickFormatter={shortTitle}
                  padding={{ left: 64, right: 64 }}
                />
                <YAxis stroke="var(--text-muted)" />
                <Tooltip {...TOOLTIP_STYLE} formatter={oneDecimal} />
                <Legend formatter={legendText} />
                {players.map((player) => (
                  <Line
                    key={player.key}
                    type="monotone"
                    dataKey={player.key}
                    name={nameOf(player)}
                    stroke={colorOf(player.key)}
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
                <Tooltip {...TOOLTIP_STYLE} formatter={oneDecimal} />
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
                    fill={SERIES_COLORS[index]}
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
