import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Chips } from '@/components/ui/chips'
import { onCourtApi, type CourtRally, type Team } from '@/lib/api'
import { formatNumber, formatSigned } from '@/lib/format'
import { cn } from '@/lib/utils'

import { CourtRallies } from './CourtRallies'
import {
  balance,
  bestGroups,
  decided,
  FEW_RALLIES,
  playersOf,
  tallyOf,
  wonShare,
  type OnCourt,
  type PlayerPlusMinus,
  type Tally,
} from './plusMinus'
import { parseScope } from './scope'
import { StatsTable, type StatsColumn, type StatsRow } from './StatsTable'
import { useEventTeams } from './useEventTeams'

const SIZES = ['2', '3', '6'] as const
/** Combinations shown per team before the rest is asked for. */
const SHOWN = 5

interface PlusMinusViewProps {
  eventId: string
  /** Set shown, as in the address (see scope.ts). */
  part: string
  onOpenRallies: () => void
  onWatch: (videoId: string, time: number) => void
}

/** Points won and lost with every player on the court, and the groups that do best together. */
export function PlusMinusView({ eventId, part, onOpenRallies, onWatch }: PlusMinusViewProps) {
  const { t } = useTranslation()
  // Under the key of the stats, so that whatever changes those reloads this as well.
  // DE: Unter dem Schlüssel der Statistik, damit alles, was sie ändert, auch dies neu lädt.
  const data = useQuery({
    queryKey: ['event-stats', eventId, 'on-court'],
    queryFn: () => onCourtApi.event(eventId),
  })
  const known = useEventTeams(eventId)

  if (data.isPending) {
    return <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (data.isError && !data.data) {
    return <ErrorState error={data.error} onRetry={() => void data.refetch()} />
  }
  const { set_no: setNo } = parseScope(part)
  const rallies = (data.data?.rallies ?? []).filter((rally) => !setNo || rally.set_no === setNo)
  const teams = known.filter(({ id }) => data.data?.teams.includes(id))
  const scored = decided(rallies)
  const open = rallies.filter((rally) => !rally.point_team_id && !rally.replayed).length
  if (scored.length === 0) {
    return (
      <div className="space-y-3 text-sm">
        <p className="text-muted-foreground">{t('plusMinus.noPoints')}</p>
        {rallies.length > 0 && (
          <Button size="sm" variant="outline" onClick={onOpenRallies}>
            {t('overview.toRallies')}
          </Button>
        )}
      </div>
    )
  }
  const withPlayers = teams.filter(({ id }) =>
    scored.some((rally) => rally.lineups[id].numbers.length > 0),
  )
  if (withPlayers.length === 0) {
    return <p className="text-sm text-muted-foreground">{t('plusMinus.noNumbers')}</p>
  }

  return (
    <div className="space-y-6">
      {open > 0 && (
        <div className="flex flex-col items-start gap-3 rounded-lg border border-border bg-card p-3 text-sm sm:flex-row sm:items-center">
          <span className="flex-1">
            {t('overview.withoutWinner', { count: open, total: rallies.length })}
          </span>
          <Button size="sm" variant="outline" onClick={onOpenRallies}>
            {t('overview.toRallies')}
          </Button>
        </div>
      )}
      <section className="space-y-2">
        <h2 className="text-xl font-semibold">{t('plusMinus.title')}</h2>
        <TeamLines teams={withPlayers} rallies={scored} />
        <Players teams={withPlayers} rallies={scored} onWatch={onWatch} />
      </section>
      <Groups teams={withPlayers} rallies={scored} onWatch={onWatch} />
    </div>
  )
}

interface PartProps {
  teams: Team[]
  rallies: CourtRally[]
}

/** What the shares of the players compare to, and how far the lineups can be trusted. */
function TeamLines({ teams, rallies }: PartProps) {
  const { t } = useTranslation()
  return (
    <ul className="space-y-1 text-sm">
      {teams.map((team) => {
        const all = tallyOf(rallies, team.id)
        const full = rallies.filter((rally) => rally.lineups[team.id].full).length
        return (
          <li key={team.id}>
            <span className="font-medium">{team.name}:</span>{' '}
            {t('plusMinus.team', {
              won: all.won,
              total: rallies.length,
              share: formatNumber(wonShare(all)! * 100),
            })}{' '}
            <span className={full / rallies.length < 0.8 ? 'text-warning' : 'text-muted-foreground'}>
              {t('plusMinus.known', { full, total: rallies.length })}
            </span>
          </li>
        )
      })}
    </ul>
  )
}

function Share({ of }: { of: Tally }) {
  const { t } = useTranslation()
  const share = wonShare(of)
  if (share === null) {
    return <span className="text-muted-foreground">—</span>
  }
  return (
    <span className={cn(of.won + of.lost < FEW_RALLIES && 'text-muted-foreground')}>
      {t('format.percent', { value: formatNumber(share * 100) })}
      <span className="block whitespace-nowrap text-xs text-muted-foreground">
        {of.won}:{of.lost}
      </span>
    </span>
  )
}

function Players({ teams, rallies, onWatch }: PartProps & Pick<PlusMinusViewProps, 'onWatch'>) {
  const { t } = useTranslation()
  const [open, setOpen] = useState<string | null>(null)
  type Row = StatsRow & PlayerPlusMinus
  const rows: Row[] = teams.flatMap((team) =>
    playersOf(rallies, team.id).map((player) => ({
      ...player,
      key: `${team.id}:${player.numbers[0]}`,
      label: `№${player.numbers[0]}`,
      number: player.numbers[0],
      teamId: team.id,
    })),
  )
  const difference = ({ on, off }: Row) => {
    const without = wonShare(off)
    return without === null ? null : (wonShare(on)! - without) * 100
  }
  const isFew = ({ on, off }: Row) =>
    Math.min(on.won + on.lost, off.won + off.lost) < FEW_RALLIES
  const columns: StatsColumn<Row>[] = [
    playedColumn(t('plusMinus.column.rallies')),
    balanceColumn(),
    {
      key: 'with',
      label: t('plusMinus.column.with'),
      hint: t('plusMinus.hint.with'),
      value: ({ on }) => wonShare(on),
      render: ({ on }) => <Share of={on} />,
    },
    {
      key: 'without',
      label: t('plusMinus.column.without'),
      hint: t('plusMinus.hint.without'),
      value: ({ off }) => wonShare(off),
      render: ({ off }) => <Share of={off} />,
    },
    {
      key: 'difference',
      label: t('plusMinus.column.difference'),
      hint: t('plusMinus.hint.difference'),
      value: difference,
      render: (row) => {
        const value = difference(row)
        return (
          <span className={cn(value === null || isFew(row) ? 'text-muted-foreground' : 'font-semibold')}>
            {value === null ? '—' : formatSigned(value)}
          </span>
        )
      },
      from: 'sm',
    },
  ]
  const selected = rows.find((row) => row.key === open)
  return (
    <StatsTable
      rows={rows}
      teams={teams}
      columns={columns}
      selectedKey={selected?.key ?? null}
      onSelect={(row) => setOpen(row.key === open ? null : row.key)}
      details={
        selected && (
          <CourtRallies rallies={selected.rallies} teamId={selected.teamId!} onWatch={onWatch} />
        )
      }
      caption={`${t('plusMinus.note')} ${t('plusMinus.few', { count: FEW_RALLIES })}`}
    />
  )
}

function Groups({ teams, rallies, onWatch }: PartProps & Pick<PlusMinusViewProps, 'onWatch'>) {
  const { t } = useTranslation()
  const [size, setSize] = useState<string>('2')
  const [all, setAll] = useState(false)
  const [open, setOpen] = useState<string | null>(null)
  type Row = StatsRow & OnCourt
  const lists = teams.map((team) => bestGroups(rallies, team.id, Number(size)))
  // Unsorted, a table goes by number: here that is the place in the list, the best first.
  // DE: Unsortiert gilt die Nummer: hier der Platz in der Liste, die besten zuerst.
  const rows: Row[] = lists.flatMap((groups, index) =>
    groups.slice(0, all ? undefined : SHOWN).map((group, place) => ({
      ...group,
      key: `${teams[index].id}:${group.numbers.join()}`,
      label: group.numbers.map((number) => `№${number}`).join(' '),
      number: place,
      teamId: teams[index].id,
    })),
  )
  const total = lists.reduce((sum, groups) => sum + groups.length, 0)
  const more = lists.some((groups) => groups.length > SHOWN)
  const selected = rows.find((row) => row.key === open)
  return (
    <section className="space-y-3">
      <h2 className="text-xl font-semibold">{t('plusMinus.groups')}</h2>
      <Chips
        label={t('plusMinus.size')}
        value={size}
        onChange={setSize}
        items={SIZES.map((value) => ({ value, label: t(`plusMinus.sizes.${value}`) }))}
      />
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {t(size === '6' ? 'plusMinus.noSixes' : 'plusMinus.noGroups', { count: FEW_RALLIES })}
        </p>
      ) : (
        <StatsTable
          heading={t('plusMinus.together')}
          rows={rows}
          teams={teams}
          columns={[
            {
              key: 'with',
              label: t('plusMinus.column.share'),
              value: ({ on }) => wonShare(on),
              render: ({ on }) => <Share of={on} />,
            },
            balanceColumn(),
            playedColumn(t('plusMinus.column.rallies')),
          ]}
          selectedKey={selected?.key ?? null}
          onSelect={(row) => setOpen(row.key === open ? null : row.key)}
          details={
            selected && (
              <CourtRallies
                rallies={selected.rallies}
                teamId={selected.teamId!}
                onWatch={onWatch}
              />
            )
          }
          caption={`${t('plusMinus.groupsNote', { count: FEW_RALLIES })} ${size === '6' ? '' : t('plusMinus.groupsChange')}`}
        />
      )}
      {more && (
        <button
          type="button"
          onClick={() => setAll((value) => !value)}
          className="min-h-11 text-sm text-muted-foreground underline hover:text-foreground"
        >
          {all ? t('plusMinus.onlyBest') : t('plusMinus.showAll', { count: total })}
        </button>
      )}
    </section>
  )
}

function playedColumn<Row extends StatsRow & OnCourt>(label: string): StatsColumn<Row> {
  return {
    key: 'rallies',
    label,
    value: (row) => row.rallies.length,
    render: (row) => row.rallies.length,
    from: 'sm',
  }
}

function balanceColumn<Row extends StatsRow & OnCourt>(): StatsColumn<Row> {
  return {
    key: 'balance',
    label: '+/−',
    value: (row) => balance(row.on),
    render: (row) => <span className="font-semibold">{formatSigned(balance(row.on))}</span>,
  }
}
