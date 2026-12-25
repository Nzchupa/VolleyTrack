import { useRef, useState } from 'react'

import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { ErrorState } from '@/components/ErrorState'
import { Chips } from '@/components/ui/chips'
import { parseScope } from '@/features/analysis/scope'
import { StatsTable, type StatsColumn, type StatsRow } from '@/features/analysis/StatsTable'
import { defenceApi, type Fall, type Team } from '@/lib/api'
import { formatClock, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

import { CourtDiagram } from './CourtDiagram'
import { byPlayer, cellsOf, isEmpty, isServe, weakestCell, type PlayerDefence } from './defence'
import { pick } from './pick'
import { inside, watchFrom } from './place'
import { TeamPlayerFilter } from './TeamPlayerFilter'

const HOWS = ['untouched', 'touched', 'block'] as const
type How = (typeof HOWS)[number]

const COLOR: Record<How, string> = {
  untouched: 'var(--danger)',
  touched: 'var(--warning)',
  block: 'var(--info)',
}

const HITS = ['all', 'serve', 'attack'] as const
type Hit = (typeof HITS)[number]

const VIEW = [-1.5, 9.8] as const

type Row = StatsRow & PlayerDefence

interface DefenceViewProps {
  eventId: string
  part: string
  teams: Team[]
  onWatch: (videoId: string, time: number) => void
  onShowPlayer: (playerKey: string) => void
}

/** Where the ball came down on a team's half, and who stood closest. */
export function DefenceView({ eventId, part, teams, onWatch, onShowPlayer }: DefenceViewProps) {
  const { t } = useTranslation()
  const data = useQuery({
    queryKey: ['event-defence', eventId, part],
    queryFn: () => defenceApi.event(eventId, parseScope(part)),
    placeholderData: keepPreviousData,
  })
  const [team, setTeam] = useState('')
  const [player, setPlayer] = useState('')
  const [hit, setHit] = useState<Hit>('all')
  const [only, setOnly] = useState<How | null>(null)
  const [chosen, setChosen] = useState<string | null>(null)
  const map = useRef<HTMLDivElement>(null)

  if (data.isPending) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (data.isError && !data.data) {
    return <ErrorState error={data.error} onRetry={() => void data.refetch()} />
  }
  const { falls: allFalls, held: allHeld, near_m: near } = data.data!
  if (allFalls.length === 0) {
    return <p className="text-sm text-muted-foreground">{t('defence.none')}</p>
  }

  // Falls and held balls together, so that a team or player with only one of them can be chosen.
  // DE: Beides zusammen, damit auch wählbar ist, wer nur gefallene oder nur gehaltene hat.
  const picked = pick([...allFalls, ...allHeld], teams, team, player)
  const wanted = ({ hit: from }: Pick<Fall, 'hit'>) =>
    hit === 'all' || (from !== null && isServe(from) === (hit === 'serve'))
  const isFall = (item: (typeof picked.shown)[number]): item is Fall => 'how' in item
  const here = picked.shown.filter(wanted)
  const falls = here.filter(isFall)
  const held = here.filter((item) => !isFall(item))
  const shown = only ? falls.filter((fall) => fall.how === only) : falls
  const selected = shown.find((fall) => fall.id === chosen) ?? null
  const guessed = shown.filter((fall) => !fall.seen).length
  const cells = cellsOf(falls, held)
  const most = Math.max(...cells.map((cell) => cell.falls))
  const weakest = weakestCell(cells)
  const empty = falls.filter((fall) => fall.how === 'untouched' && isEmpty(fall, near)).length
  const toggle = (id: string) => setChosen(selected?.id === id ? null : id)

  const chooseInList = (id: string) => {
    toggle(id)
    // On a phone the map is above the list and may be out of sight.
    // DE: Am Handy liegt die Karte über der Liste und ist womöglich nicht zu sehen.
    map.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  }

  const nameOf = ({ number, label }: Fall['players'][number]) =>
    number != null ? `№${number}` : t('defence.player', { label })
  const closest = (fall: Fall) =>
    fall.players.length > 0
      ? t('defence.closest', {
          player: nameOf(fall.players[0]),
          away: formatNumber(fall.players[0].away_m, 1),
        })
      : t('defence.nobody')

  const rows: Row[] = byPlayer(allFalls.filter(wanted), allHeld.filter(wanted), near).map(
    (item) => ({
      ...item,
      key: `player:${item.team_id}:${item.number}`,
      label: item.number != null ? `№${item.number}` : t('actions.unknownPlayer'),
      teamId: item.team_id,
    }),
  )
  const columns = (['held', 'near', 'far'] as const).map((key): StatsColumn<Row> => ({
    key,
    label: t(`defence.column.${key}`),
    hint: t(`defence.columnHint.${key}`, { near: formatNumber(near) }),
    value: (row) => row[key],
    render: (row) => row[key],
  }))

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
        <Chips
          label={t('defence.after')}
          value={hit}
          onChange={(value) => setHit(value as Hit)}
          items={HITS.map((value) => ({
            value,
            label: t(`defence.hits.${value}`),
          }))}
        />
      </div>
      <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-[minmax(0,26rem)_minmax(0,1fr)]">
        <div ref={map} className="scroll-my-20 self-start">
          <CourtDiagram
            label={t('defence.map', { count: shown.length })}
            from={VIEW[0]}
            to={VIEW[1]}
          >
            {cells.map((cell) => (
              <rect
                key={`${cell.row} ${cell.column}`}
                x={cell.x}
                y={-cell.y - 3}
                width={3}
                height={3}
                fill="var(--danger)"
                fillOpacity={most > 0 ? (cell.falls / most) * 0.35 : 0}
                stroke="var(--court-line)"
                strokeOpacity={0.25}
                strokeWidth={0.03}
                strokeDasharray="0.15 0.15"
              />
            ))}
            {shown.map((fall) => {
              const { x, y } = inside(fall.at, ...VIEW)
              return (
                // The list beside the map does the same for the keyboard.
                // DE: Die Liste neben der Karte leistet dasselbe für die Tastatur.
                <g
                  key={fall.id}
                  className={cn(
                    'cursor-pointer transition-opacity',
                    selected && selected !== fall && 'opacity-20',
                  )}
                  onClick={() => toggle(fall.id)}
                >
                  <title>
                    {[t(`defence.how.${fall.how}`), closest(fall), formatClock(fall.t_s)].join(
                      ' · ',
                    )}
                  </title>
                  <circle cx={x} cy={y} r={0.5} fill="transparent" />
                  <Shape how={fall.how} x={x} y={y} r={0.22} faint={!fall.seen} />
                </g>
              )
            })}
            {/* Above the marks, or they would cross out the numbers.
              DE: Über den Zeichen, sonst streichen diese die Zahlen durch. */}
            {!selected &&
              cells.map(
                (cell) =>
                  cell.total > 0 && (
                    <text
                      key={`${cell.row} ${cell.column}`}
                      x={cell.x + 1.5}
                      y={-cell.y - 2.35}
                      textAnchor="middle"
                      fontSize={0.6}
                      fill="var(--text)"
                      stroke="var(--court-floor)"
                      strokeWidth={0.2}
                      paintOrder="stroke"
                      className="pointer-events-none font-display font-semibold"
                    >
                      {t('defence.of', { falls: cell.falls, total: cell.total })}
                    </text>
                  ),
              )}
            {selected && <Standing fall={selected} />}
          </CourtDiagram>
        </div>
        <div className="min-w-0 space-y-4">
          <dl className="flex flex-wrap gap-x-8 gap-y-3">
            <Figure
              title={t('defence.total')}
              value={falls.length}
              hint={t('defence.totalHint', { count: here.length })}
            />
            <Figure
              title={t('defence.empty')}
              value={empty}
              hint={t('defence.emptyHint', { near: formatNumber(near) })}
            />
            {weakest && (
              <Figure
                title={t('defence.weakest')}
                value={t(`defence.cell.${weakest.row}.${weakest.column}`)}
                hint={t('defence.weakestHint', {
                  falls: weakest.falls,
                  total: weakest.total,
                })}
              />
            )}
          </dl>
          <div role="group" aria-label={t('defence.hows')} className="flex flex-wrap gap-2">
            {HOWS.map((how) => (
              <button
                key={how}
                type="button"
                aria-pressed={only === how}
                onClick={() => setOnly(only === how ? null : how)}
                className={cn(
                  'inline-flex min-h-11 items-center gap-2 rounded-full border px-3 text-sm transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-9',
                  only === how ? 'border-ring bg-secondary' : 'border-input hover:bg-accent',
                )}
              >
                <Mark how={how} />
                {t(`defence.how.${how}`)}
                <span className="font-semibold tabular-nums">
                  {falls.filter((fall) => fall.how === how).length}
                </span>
              </button>
            ))}
          </div>
          {shown.length === 0 ? (
            <p className="text-sm text-muted-foreground">{t('defence.noneHere')}</p>
          ) : (
            <ul
              aria-label={t('defence.list')}
              className="max-h-96 divide-y divide-border overflow-y-auto rounded-lg border border-border"
            >
              {shown.map((fall) => (
                <li key={fall.id} className={cn('flex', selected === fall && 'bg-secondary')}>
                  <button
                    type="button"
                    aria-pressed={selected === fall}
                    onClick={() => chooseInList(fall.id)}
                    className="flex min-h-11 min-w-0 flex-1 items-center gap-3 px-3 py-2 text-left text-sm hover:bg-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                  >
                    <Mark how={fall.how} />
                    <span className="w-12 shrink-0 tabular-nums text-muted-foreground">
                      {formatClock(fall.t_s)}
                    </span>
                    <span className="min-w-0">
                      {closest(fall)}
                      <span className="block text-xs text-muted-foreground">
                        {[
                          fall.hit &&
                            `${t(`actions.kind.${fall.hit.kind}`)} ${
                              fall.hit.number != null
                                ? `№${fall.hit.number}`
                                : t('shots.unknownPlayer')
                            }`,
                          !fall.seen && t('defence.unsure'),
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </span>
                    </span>
                  </button>
                  <button
                    type="button"
                    aria-label={t('defence.watch', {
                      time: formatClock(fall.t_s),
                    })}
                    onClick={() => onWatch(fall.video_id, watchFrom(fall))}
                    className="flex w-11 shrink-0 items-center justify-center text-muted-foreground hover:bg-secondary hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                  >
                    <Play size={16} aria-hidden />
                  </button>
                </li>
              ))}
            </ul>
          )}
          <p className="text-sm text-muted-foreground">
            {[
              t('defence.hint'),
              t('defence.note'),
              t('defence.estimate'),
              guessed > 0 && t('defence.guessed', { count: guessed, total: shown.length }),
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
        caption={t('players.sortHint')}
      />
    </div>
  )
}

function Figure({ title, value, hint }: { title: string; value: number | string; hint: string }) {
  return (
    <div>
      <dt className="text-xs text-muted-foreground">{title}</dt>
      <dd
        className={cn(
          'font-display font-semibold tabular-nums',
          typeof value === 'number' ? 'text-3xl' : 'text-xl leading-9',
        )}
      >
        {value}
      </dd>
      <dd className="text-xs text-muted-foreground">{hint}</dd>
    </div>
  )
}

/** The team at the moment the ball came down, with the way of the closest player to it. */
function Standing({ fall }: { fall: Fall }) {
  const ball = inside(fall.at, ...VIEW)
  return (
    <g className="pointer-events-none">
      {/* The closest last, so that nobody covers it (DE: der Nächste zuletzt, also obenauf). */}
      {fall.players
        .map((player, index) => ({
          ...player,
          ...inside(player.at, ...VIEW),
          first: index === 0,
        }))
        .reverse()
        .map(({ label, x, y, first }) => (
          <g key={label}>
            {first && (
              <line
                x1={x}
                y1={y}
                x2={ball.x}
                y2={ball.y}
                stroke="var(--accent-text)"
                strokeWidth={0.07}
                strokeDasharray="0.2 0.15"
              />
            )}
            <circle
              cx={x}
              cy={y}
              r={0.42}
              fill={first ? 'var(--accent)' : 'var(--surface-2)'}
              stroke="var(--court-line)"
              strokeWidth={0.04}
            />
            <text
              x={x}
              y={y + 0.17}
              textAnchor="middle"
              fontSize={0.46}
              fontWeight={700}
              fill={first ? 'var(--on-accent)' : 'var(--text)'}
            >
              {label}
            </text>
          </g>
        ))}
      <Shape how={fall.how} x={ball.x} y={ball.y} r={0.22} faint={!fall.seen} />
    </g>
  )
}

interface ShapeProps {
  how: How
  x: number
  y: number
  r: number
  /** The place is only estimated. */
  faint?: boolean
}

/** How the ball was lost as a shape too, not by colour alone. */
function Shape({ how, x, y, r, faint }: ShapeProps) {
  const color = COLOR[how]
  const opacity = faint ? 0.55 : 1
  if (how === 'untouched') {
    return (
      <path
        d={`M${x - r} ${y - r}L${x + r} ${y + r}M${x - r} ${y + r}L${x + r} ${y - r}`}
        stroke={color}
        strokeWidth={r * 0.6}
        opacity={opacity}
      />
    )
  }
  if (how === 'block') {
    return (
      <rect
        x={x - r * 1.3}
        y={y - r / 2}
        width={r * 2.6}
        height={r}
        fill={color}
        opacity={opacity}
      />
    )
  }
  return (
    <circle
      cx={x}
      cy={y}
      r={r}
      fill="var(--court-floor)"
      stroke={color}
      strokeWidth={r * 0.5}
      opacity={opacity}
    />
  )
}

function Mark({ how }: { how: How }) {
  return (
    <svg viewBox="-8 -8 16 16" width={14} height={14} aria-hidden className="shrink-0">
      <Shape how={how} x={0} y={0} r={5} />
    </svg>
  )
}
