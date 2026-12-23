import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { teamsApi, type EventScore, type RotationRow, type Team } from '@/lib/api'

import { RotationTable } from './RotationTable'

const row = (won: number, lost: number, server?: number): RotationRow => ({
  zones: server ? { '1': server, '2': 2, '3': 3, '4': 4, '5': 5, '6': 6 } : null,
  won,
  lost,
  serve_won: won,
  serve_lost: 0,
  receive_won: 0,
  receive_lost: lost,
})
const set = (set_no: number, rows: RotationRow[], missing_points = 0) => ({
  set_no,
  missing_points,
  unknown_serve: false,
  rows: rows.map((item, rotation) => ({ ...item, rotation })),
})
const score = (rotations: EventScore['rotations']) =>
  ({ rallies: [{ point_team_id: 'a' }], rotations }) as unknown as EventScore

beforeEach(() => {
  vi.spyOn(teamsApi, 'list').mockResolvedValue([
    { id: 'a', name: 'Гості' },
    { id: 'b', name: 'Наші', is_mine: true },
  ] as Team[])
})

it('starts with my team and the total, and can show one set', async () => {
  render(
    <Providers>
      <RotationTable
        score={score([
          { team_id: 'a', sets: [set(1, [row(1, 1)])], total: null },
          {
            team_id: 'b',
            sets: [set(1, [row(2, 5, 7)]), set(2, [row(4, 1, 7)], 2)],
            total: [row(6, 6, 7)],
          },
        ])}
      />
    </Providers>,
  )
  const line = async () => within((await screen.findByText('№7 у зоні 1')).closest('tr')!)
  expect((await line()).getByText('0')).toBeVisible()
  expect(screen.getByText(/Розіграшів без переможця: 2/)).toBeVisible()
  fireEvent.change(screen.getByLabelText('Сет'), { target: { value: '1' } })
  expect((await line()).getByText('−3')).toBeVisible()
  expect(screen.queryByText(/без переможця/)).toBeNull()
})

it('shows one set at a time without lineups', async () => {
  render(
    <Providers>
      <RotationTable
        score={score([{ team_id: 'a', sets: [set(1, [row(3, 1), row(0, 0)])], total: null }])}
      />
    </Providers>,
  )
  expect(await screen.findByText('Початкова')).toBeVisible()
  expect(screen.getByText('Поворотів: 1')).toBeVisible()
  expect(screen.getByText('+2')).toBeVisible()
  expect(screen.queryByRole('option', { name: 'Усі сети' })).toBeNull()
})
