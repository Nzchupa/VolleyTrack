import { useState } from 'react'

import { useTranslation } from 'react-i18next'

import { ErrorState } from '@/components/ErrorState'
import { Chips } from '@/components/ui/chips'
import type { Shot, Team } from '@/lib/api'
import { formatClock, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

import { CourtDiagram } from './CourtDiagram'
import { MomentList } from './MomentList'
import { pick } from './pick'
import { inside, watchFrom } from './place'
import { TeamPlayerFilter } from './TeamPlayerFilter'
import { isUnsure, useShots } from './useShots'

const RESULTS = ['point', 'played', 'blocked', 'error'] as const
type Result = (typeof RESULTS)[number]

const COLOR: Record<Result, string> = {
  point: 'var(--accent-text)',
  played: 'var(--text-muted)',
  blocked: 'var(--warning)',
  error: 'var(--danger)',
}

/** What of the court is shown: serves start behind the end line, attacks near the net. */
const VIEW = { attack: [2, 21], serve: [-2, 21] } as const

/** Zones of the other half, as the attacker sees them: corner nearest to the left line. */
const ZONES: [zone: number, x: number, y: number, depth: number][] = [
  [2, 0, 9, 3],
  [3, 3, 9, 3],
  [4, 6, 9, 3],
  [1, 0, 12, 6],
  [6, 3, 12, 6],
  [5, 6, 12, 6],
]

interface ShotViewProps {
  eventId: string
  part: string
  teams: Team[]
  onWatch: (videoId: string, time: number) => void
}

/** The map for an event, a set or a rally. */
export function ShotView({ eventId, part, teams, onWatch }: ShotViewProps) {
  const { t } = useTranslation()
  const data = useShots(eventId, part)

  if (data.isPending) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (data.isError && !data.data) {
    return <ErrorState error={data.error} onRetry={() => void data.refetch()} />
  }
  return (
    <ShotMap
      all={data.data?.shots ?? []}
      teams={teams}
      stale={data.isPlaceholderData}
      onWatch={onWatch}
    />
  )
}

interface ShotMapProps {
  all: Shot[]
  teams: Team[]
  /** Old shots are still shown while the new ones load. */
  stale?: boolean
  onWatch: (videoId: string, time: number) => void
}

/** Where the attacks and serves of a team or player started and where the ball went. */
export function ShotMap({ all, teams, stale, onWatch }: ShotMapProps) {
  const { t } = useTranslation()
  const [kind, setKind] = useState<'attack' | 'serve'>('attack')
  const [team, setTeam] = useState('')
  const [player, setPlayer] = useState('')
  const [only, setOnly] = useState<Result | null>(null)

  // The teams come from all shots, so that switching to serves keeps the chosen one.
  // DE: Teams aus allen Schlägen, damit der Wechsel zu Aufschlägen das gewählte behält.
  const picked = pick(all, teams, team, player)
  const shots = picked.shown.filter(
    (shot) => (shot.kind === 'serve' || shot.kind === 'ace') === (kind === 'serve'),
  )
  const counts = Object.fromEntries(
    RESULTS.map((result) => [result, shots.filter((shot) => shot.result === result).length]),
  ) as Record<Result, number>
  const shown = only ? shots.filter((shot) => shot.result === only) : shots
  const placed = shown.filter((shot) => shot.from && shot.to)
  const zoned = shown.filter((shot) => shot.zone !== null)
  const share = (zone: number) =>
    zoned.length ? zoned.filter((shot) => shot.zone === zone).length / zoned.length : 0
  const most = Math.max(...ZONES.map(([zone]) => share(zone)))
  const [from, to] = VIEW[kind]
  const percent = (value: number) => t('format.percent', { value: formatNumber(value * 100) })
  const results = RESULTS.filter((result) => kind === 'attack' || result !== 'blocked')

  const describe = (shot: Shot) => (
    <>
      <Mark result={shot.result} />
      {t(`actions.kind.${shot.kind}`)}
      <span className="text-muted-foreground">
        {[
          t(`shots.result.${shot.result}`),
          shot.zone !== null && t('compare.zone', { zone: shot.zone }),
          isUnsure(shot) && t('actions.autoUnsure'),
        ]
          .filter(Boolean)
          .join(' · ')}
      </span>
    </>
  )

  return (
    <div className={cn('space-y-4', stale && 'opacity-50')}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Chips
          label={t('shots.kind')}
          value={kind}
          onChange={(value) => {
            setKind(value as typeof kind)
            setOnly(null)
          }}
          items={(['attack', 'serve'] as const).map((value) => ({
            value,
            label: t(`shots.kinds.${value}`),
          }))}
        />
        <TeamPlayerFilter
          teams={picked.active}
          teamId={picked.teamId}
          onTeamChange={setTeam}
          numbers={picked.numbers}
          number={picked.number}
          onNumberChange={setPlayer}
        />
      </div>
      {shots.length === 0 ? (
        <p className="text-sm text-muted-foreground">{t(`shots.none.${kind}`)}</p>
      ) : (
        <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
          <CourtDiagram
            label={t(`shots.map.${kind}`, { count: placed.length })}
            from={from}
            to={to}
          >
            {ZONES.map(([zone, x, y, depth]) => (
              <rect
                key={zone}
                x={x}
                y={-y - depth}
                width={3}
                height={depth}
                fill="var(--accent)"
                opacity={most > 0 ? (share(zone) / most) * 0.3 : 0}
              />
            ))}
            {placed.map((shot) => (
              <ShotLine
                key={shot.id}
                shot={shot}
                a={inside(shot.from!, from, to)}
                b={inside(shot.to!, from, to)}
                title={[
                  shot.number != null ? `№${shot.number}` : t('shots.unknownPlayer'),
                  t(`actions.kind.${shot.kind}`),
                  t(`shots.result.${shot.result}`),
                  formatClock(shot.t_s),
                ].join(' · ')}
                onClick={() => onWatch(shot.video_id, watchFrom(shot))}
              />
            ))}
            {/* Above the lines, or they would cross out the numbers.
                DE: Über den Linien, sonst streichen diese die Zahlen durch. */}
            {ZONES.map(([zone, x, y, depth]) => (
              <text
                key={zone}
                x={x + 1.5}
                y={-y - depth + 0.9}
                textAnchor="middle"
                fontSize={0.65}
                fill="var(--text)"
                stroke="var(--court-floor)"
                strokeWidth={0.2}
                paintOrder="stroke"
                className="pointer-events-none font-display font-semibold"
              >
                {percent(share(zone))}
              </text>
            ))}
          </CourtDiagram>
          <div className="space-y-4">
            <dl className="flex flex-wrap gap-x-8 gap-y-3">
              <div>
                <dt className="text-xs text-muted-foreground">{t(`shots.total.${kind}`)}</dt>
                <dd className="font-display text-3xl font-semibold tabular-nums">{shots.length}</dd>
              </div>
              <div>
                <dt className="text-xs text-muted-foreground">{t('shots.efficiency')}</dt>
                <dd className="font-display text-3xl font-semibold tabular-nums">
                  {percent((counts.point - counts.error - counts.blocked) / shots.length)}
                </dd>
                <dd className="text-xs text-muted-foreground">
                  {t(`shots.efficiencyHint.${kind}`)}
                </dd>
              </div>
            </dl>
            <div role="group" aria-label={t('shots.results')} className="flex flex-wrap gap-2">
              {results.map((result) => (
                <button
                  key={result}
                  type="button"
                  aria-pressed={only === result}
                  onClick={() => setOnly(only === result ? null : result)}
                  className={cn(
                    'inline-flex min-h-11 items-center gap-2 rounded-full border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-9',
                    only === result ? 'border-ring bg-secondary' : 'border-input hover:bg-accent',
                  )}
                >
                  <Mark result={result} />
                  {t(`shots.result.${result}`)}
                  <span className="font-semibold tabular-nums">{counts[result]}</span>
                </button>
              ))}
            </div>
            <MomentList items={shown} describe={describe} onWatch={onWatch} />
            <p className="text-sm text-muted-foreground">
              {[
                t('shots.hintMap'),
                t('shots.zones'),
                placed.some(isUnsure) && t('shots.unsure'),
                t('shots.estimate'),
                shown.length > placed.length &&
                  t('shots.noPlace', { count: shown.length - placed.length }),
              ]
                .filter(Boolean)
                .join(' ')}
            </p>
          </div>
        </div>
      )}
    </div>
  )
}

interface ShotLineProps {
  shot: Shot
  a: { x: number; y: number }
  b: { x: number; y: number }
  title: string
  onClick: () => void
}

function ShotLine({ shot, a, b, title, onClick }: ShotLineProps) {
  const color = COLOR[shot.result]
  return (
    // The list beside the map does the same for the keyboard.
    // DE: Die Liste neben der Karte leistet dasselbe für die Tastatur.
    <g className="group cursor-pointer" onClick={onClick}>
      <title>{title}</title>
      <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="transparent" strokeWidth={0.7} />
      <line
        x1={a.x}
        y1={a.y}
        x2={b.x}
        y2={b.y}
        stroke={color}
        strokeWidth={0.09}
        strokeDasharray={isUnsure(shot) ? '0.35 0.25' : undefined}
        className="opacity-80 group-hover:opacity-100 group-hover:[stroke-width:0.18]"
      />
      <circle cx={a.x} cy={a.y} r={0.13} fill={color} />
      <Shape result={shot.result} x={b.x} y={b.y} r={0.2} />
    </g>
  )
}

/** Result as a shape too, not by colour alone. */
function Shape({ result, x, y, r }: { result: Result; x: number; y: number; r: number }) {
  const color = COLOR[result]
  if (result === 'error') {
    return (
      <path
        d={`M${x - r} ${y - r}L${x + r} ${y + r}M${x - r} ${y + r}L${x + r} ${y - r}`}
        stroke={color}
        strokeWidth={r * 0.6}
      />
    )
  }
  if (result === 'blocked') {
    return <rect x={x - r * 1.3} y={y - r / 2} width={r * 2.6} height={r} fill={color} />
  }
  return (
    <circle
      cx={x}
      cy={y}
      r={r}
      fill={result === 'point' ? color : 'var(--court-floor)'}
      stroke={color}
      strokeWidth={r * 0.4}
    />
  )
}

function Mark({ result }: { result: Result }) {
  return (
    <svg viewBox="-8 -8 16 16" width={14} height={14} aria-hidden className="shrink-0">
      <Shape result={result} x={0} y={0} r={5} />
    </svg>
  )
}
