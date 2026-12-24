import { Fragment, useState, type ReactNode } from 'react'

import { ArrowDown, ArrowUp } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import type { Team } from '@/lib/api'
import { cn } from '@/lib/utils'

export interface StatsRow {
  key: string
  label: string
  number: number | null
  teamId: string | null
}

export interface StatsColumn<Row extends StatsRow> {
  key: string
  label: string
  /** Longer explanation of a short heading. */
  hint?: string
  /** What the column is sorted by; null goes last. */
  value: (row: Row) => number | null
  render: (row: Row) => ReactNode
  /** Draws the value as a bar as well, relative to the best of all rows. */
  bar?: boolean
  /** From which width on the column is shown; always without it. */
  from?: 'sm' | '2xl'
}

const FROM = { sm: 'hidden sm:table-cell', '2xl': 'hidden 2xl:table-cell' }

interface Sort {
  key: string
  down: boolean
}

/** Rows in the order of a column, best first; equal and unknown ones by jersey number. */
export function sortRows<Row extends StatsRow>(
  rows: Row[],
  column: StatsColumn<Row> | undefined,
  down: boolean,
): Row[] {
  const byNumber = (a: Row, b: Row) => (a.number ?? Infinity) - (b.number ?? Infinity) || 0
  return [...rows].sort((a, b) => {
    if (!column) return byNumber(a, b)
    const x = column.value(a)
    const y = column.value(b)
    if (x === null || y === null) return Number(x === null) - Number(y === null) || byNumber(a, b)
    return (down ? y - x : x - y) || byNumber(a, b)
  })
}

interface StatsTableProps<Row extends StatsRow> {
  /** Over the first column, if its rows are not players. */
  heading?: string
  rows: Row[]
  columns: StatsColumn<Row>[]
  /** In the order in which they are shown; other rows follow as "without a team". */
  teams: Team[]
  /** Old numbers are still shown while the new ones load. */
  stale?: boolean
  selectedKey?: string | null
  onSelect: (row: Row) => void
  /** Shown right under the selected row, on screens without room for it at the side. */
  details?: ReactNode
  caption?: ReactNode
}

/** Players grouped by team, sortable by every column. */
export function StatsTable<Row extends StatsRow>({
  heading,
  rows,
  columns,
  teams,
  stale,
  selectedKey,
  onSelect,
  details,
  caption,
}: StatsTableProps<Row>) {
  const { t } = useTranslation()
  const [sort, setSort] = useState<Sort | null>(null)
  const sorted = sortRows(
    rows,
    columns.find((column) => column.key === sort?.key),
    sort?.down ?? true,
  )
  const known = new Set(teams.map((team) => team.id))
  const groups = [
    ...teams.map((team) => ({
      id: team.id,
      name: team.name,
      color: team.color_primary as string | undefined,
      rows: sorted.filter((row) => row.teamId === team.id),
    })),
    {
      id: '',
      name: t('players.noTeam'),
      color: undefined,
      rows: sorted.filter((row) => !row.teamId || !known.has(row.teamId)),
    },
  ].filter((group) => group.rows.length > 0)
  const best = new Map(
    columns
      .filter((column) => column.bar)
      .map((column) => [column.key, Math.max(0, ...rows.map((row) => column.value(row) ?? 0))]),
  )

  // Best first, then the other way round, then back to the jersey numbers.
  // DE: Erst die Besten, dann umgekehrt, dann zurück zu den Nummern.
  const press = (key: string) =>
    setSort((now) =>
      now?.key !== key ? { key, down: true } : now.down ? { key, down: false } : null,
    )

  return (
    <div className={cn(stale && 'opacity-50')} aria-busy={stale}>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-muted-foreground">
              <th scope="col" className="sticky left-0 bg-background p-2 text-left font-medium">
                {heading ?? t('actions.player')}
              </th>
              {columns.map((column) => {
                const on = sort?.key === column.key
                const Arrow = on && !sort.down ? ArrowUp : ArrowDown
                return (
                  <th
                    key={column.key}
                    scope="col"
                    aria-sort={on ? (sort.down ? 'descending' : 'ascending') : 'none'}
                    className={cn('p-0 text-right font-medium', column.from && FROM[column.from])}
                  >
                    <button
                      type="button"
                      title={column.hint}
                      onClick={() => press(column.key)}
                      className={cn(
                        'inline-flex min-h-11 w-full items-center justify-end gap-1 rounded px-2 text-right hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring',
                        on && 'text-foreground',
                      )}
                    >
                      {on && <Arrow size={14} aria-hidden className="shrink-0" />}
                      {column.label}
                    </button>
                  </th>
                )
              })}
            </tr>
          </thead>
          {groups.map((group) => (
            <tbody key={group.id}>
              <tr>
                <th
                  scope="rowgroup"
                  colSpan={columns.length + 1}
                  className="px-2 pb-2 pt-5 text-left font-semibold"
                >
                  <span className="flex items-center gap-2">
                    {group.color && (
                      // Team colours are the owner's data (team library), not UI styling.
                      <span
                        aria-hidden
                        className="h-3 w-3 shrink-0 rounded-full border border-input"
                        style={{ backgroundColor: group.color }}
                      />
                    )}
                    {group.name}
                  </span>
                </th>
              </tr>
              {group.rows.map((row) => {
                const on = row.key === selectedKey
                return (
                  <Fragment key={row.key}>
                    <tr
                      onClick={() => onSelect(row)}
                      className={cn(
                        'group cursor-pointer border-t border-border',
                        on ? 'bg-secondary' : 'hover:bg-accent',
                      )}
                    >
                      <td
                        className={cn(
                          'sticky left-0 border-l-2 p-0 group-hover:bg-accent',
                          on
                            ? 'border-l-primary bg-secondary'
                            : 'border-l-transparent bg-background',
                        )}
                      >
                        {/* The row is a mouse shortcut; the button is what the keyboard reaches.
                          DE: Die Zeile ist nur für die Maus; die Tastatur erreicht den Knopf. */}
                        <button
                          type="button"
                          aria-pressed={selectedKey === undefined ? undefined : on}
                          className="min-h-11 w-full whitespace-nowrap rounded px-2 text-left font-semibold underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                        >
                          {row.label}
                        </button>
                      </td>
                      {columns.map((column) => {
                        const top = best.get(column.key) ?? 0
                        return (
                          <td
                            key={column.key}
                            className={cn(
                              'px-2 py-1 text-right tabular-nums',
                              column.from && FROM[column.from],
                              on && sort?.key === column.key && 'font-semibold',
                            )}
                          >
                            {column.render(row)}
                            {top > 0 && (
                              <span
                                aria-hidden
                                className="mt-1 block h-1 rounded-full bg-secondary"
                              >
                                <span
                                  className="ml-auto block h-full rounded-full bg-primary"
                                  style={{ width: `${((column.value(row) ?? 0) / top) * 100}%` }}
                                />
                              </span>
                            )}
                          </td>
                        )
                      })}
                    </tr>
                    {on && details && (
                      <tr>
                        <td colSpan={columns.length + 1} className="bg-secondary p-3">
                          {details}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          ))}
        </table>
      </div>
      {caption && <p className="max-w-prose px-2 py-3 text-xs text-muted-foreground">{caption}</p>}
    </div>
  )
}
