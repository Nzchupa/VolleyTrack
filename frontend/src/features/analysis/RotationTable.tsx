import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { teamsApi, type EventScore, type RotationRow } from '@/lib/api'

// As the team sees the court: front row 4-3-2, back row 5-6-1.
// DE: Wie das Team das Feld sieht: vorne 4-3-2, hinten 5-6-1.
const GRID = ['4', '3', '2', '5', '6', '1']

/** Points won and lost by a team in each of its six rotations. */
export function RotationTable({ score }: { score: EventScore }) {
  const { t } = useTranslation()
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const [chosenTeam, setChosenTeam] = useState('')
  const [chosenSet, setChosenSet] = useState('')

  const tables = score.rotations ?? []
  const teamOf = (id: string) => teams.data?.find((team) => team.id === id)
  const table =
    tables.find((item) => item.team_id === chosenTeam) ??
    tables.find((item) => teamOf(item.team_id)?.is_mine) ??
    tables[0]
  if (!table) {
    return null
  }

  const title = <h2 className="text-lg font-semibold">{t('rotations.title')}</h2>
  if (!score.rallies.some((rally) => rally.point_team_id)) {
    return (
      <section className="space-y-2">
        {title}
        <p className="text-sm text-muted-foreground">{t('rotations.noPoints')}</p>
      </section>
    )
  }

  // Sets can only be added up when every one has its lineup; otherwise show one at a time.
  // DE: Sätze lassen sich nur mit Aufstellung in jedem Satz addieren; sonst einzeln zeigen.
  const inSet =
    table.sets.find((set) => String(set.set_no) === chosenSet) ??
    (table.total ? undefined : table.sets[0])
  const rows: RotationRow[] = inSet?.rows ?? table.total ?? []
  const warned = inSet ? [inSet] : table.sets
  const missing = warned.reduce((sum, set) => sum + set.missing_points, 0)
  const unknownServe = warned.filter((set) => set.unknown_serve).map((set) => set.set_no)

  const name = (row: RotationRow) =>
    row.zones?.['1'] != null
      ? t('rotations.server', { number: row.zones['1'] })
      : row.rotation
        ? t('rotations.turns', { count: row.rotation })
        : t('rotations.start')

  return (
    <section className="space-y-3">
      {title}
      <div className="flex flex-wrap gap-4">
        <div className="w-full max-w-48 space-y-2">
          <Label htmlFor="rotation-team">{t('players.team')}</Label>
          <Select
            id="rotation-team"
            value={table.team_id}
            onChange={(event) => setChosenTeam(event.target.value)}
          >
            {tables.map((item) => (
              <option key={item.team_id} value={item.team_id}>
                {teamOf(item.team_id)?.name ?? '—'}
              </option>
            ))}
          </Select>
        </div>
        <div className="w-full max-w-48 space-y-2">
          <Label htmlFor="rotation-set">{t('rallies.set')}</Label>
          <Select
            id="rotation-set"
            value={inSet ? String(inSet.set_no) : ''}
            onChange={(event) => setChosenSet(event.target.value)}
          >
            {table.total && <option value="">{t('rotations.allSets')}</option>}
            {table.sets.map((set) => (
              <option key={set.set_no} value={set.set_no}>
                {t('score.set', { no: set.set_no })}
              </option>
            ))}
          </Select>
        </div>
      </div>

      <table className="table-cards w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground">
            <th className="p-2">{t('rotations.rotation')}</th>
            <th className="p-2">{t('rotations.won')}</th>
            <th className="p-2">{t('rotations.lost')}</th>
            <th className="p-2">{t('rotations.balance')}</th>
            <th className="p-2">{t('rotations.serve')}</th>
            <th className="p-2">{t('rotations.receive')}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const balance = row.won - row.lost
            const played = row.won + row.lost > 0
            return (
              <tr
                key={row.rotation ?? row.zones?.['1']}
                className={played ? 'border-b border-border' : 'border-b border-border text-muted-foreground'}
              >
                <td className="p-2" data-label={t('rotations.rotation')}>
                  <span className="flex items-center gap-3">
                    {row.zones && Object.values(row.zones).some((n) => n !== null) && (
                      <span
                        className="grid shrink-0 grid-cols-3 rounded border border-border border-t-foreground text-center text-xs tabular-nums"
                        aria-hidden
                      >
                        {GRID.map((zone) => (
                          <span
                            key={zone}
                            className={zone === '1' ? 'w-6 font-bold text-accent-text' : 'w-6'}
                          >
                            {row.zones?.[zone] ?? '·'}
                          </span>
                        ))}
                      </span>
                    )}
                    <span className="font-medium">{name(row)}</span>
                  </span>
                </td>
                <td className="p-2 tabular-nums" data-label={t('rotations.won')}>{row.won}</td>
                <td className="p-2 tabular-nums" data-label={t('rotations.lost')}>{row.lost}</td>
                <td className="p-2 font-semibold tabular-nums" data-label={t('rotations.balance')}>
                  {played ? (balance > 0 ? `+${balance}` : balance < 0 ? `−${-balance}` : '0') : '—'}
                </td>
                <td className="p-2 tabular-nums" data-label={t('rotations.serve')}>
                  {row.serve_won}:{row.serve_lost}
                </td>
                <td className="p-2 tabular-nums" data-label={t('rotations.receive')}>
                  {row.receive_won}:{row.receive_lost}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>

      {missing > 0 && (
        <p className="text-sm text-warning">{t('rotations.missing', { count: missing })}</p>
      )}
      {unknownServe.length > 0 && (
        <p className="text-sm text-warning">
          {t('rotations.unknownServe', { sets: unknownServe.join(', ') })}
        </p>
      )}
      {!table.total && (
        <p className="text-sm text-muted-foreground">{t('rotations.lineupHint')}</p>
      )}
      <p className="text-sm text-muted-foreground">{t('rotations.note')}</p>
    </section>
  )
}
