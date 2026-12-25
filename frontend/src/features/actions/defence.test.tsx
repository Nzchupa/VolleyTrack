import { fireEvent, render, screen, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { defenceApi, type Fall, type Held, type Team } from '@/lib/api'

import { byPlayer, cellsOf, weakestCell } from './defence'
import { DefenceView } from './DefenceView'

const TEAMS = [
  { id: 'a', name: 'Наші', color_primary: '#ff0000' },
  { id: 'b', name: 'Гості', color_primary: '#0000ff' },
] as Team[]

const moment = (id: string, x_m: number, y_m: number) => ({
  id,
  video_id: 'v',
  rally_id: id,
  t_s: 65,
  team_id: 'a',
  at: { x_m, y_m },
  hit: { kind: 'attack' as const, team_id: 'b', number: 4 },
})

const stands = (number: number | null, label: string, away_m: number) => ({
  number,
  label,
  away_m,
  at: { x_m: 4, y_m: 4 },
})

const fall = (id: string, x_m: number, y_m: number, extra: Partial<Fall> = {}): Fall => ({
  ...moment(id, x_m, y_m),
  number: 7,
  how: 'untouched',
  seen: true,
  players: [stands(7, '7', 1.2), stands(null, 'A3', 4)],
  ...extra,
})

const held = (id: string, number: number, x_m: number, y_m: number): Held => ({
  ...moment(id, x_m, y_m),
  number,
})

const FALLS = [
  fall('1', 1, 1),
  fall('2', 2, 2, { how: 'touched' }),
  fall('3', 0, 0, {
    number: null,
    players: [stands(null, 'A3', 3.1)],
    seen: false,
  }),
  fall('4', 8, 8.9, {
    players: [],
    number: null,
    hit: { kind: 'serve', team_id: 'b', number: 9 },
  }),
]
const HELD = [held('h1', 7, 1, 2), held('h2', 9, 4, 4)]

it('counts the balls in nine squares and names the weakest', () => {
  const cells = cellsOf(FALLS, HELD)
  expect(cells[0]).toMatchObject({
    row: 'back',
    column: 'left',
    falls: 3,
    total: 4,
  })
  expect(cells[8]).toMatchObject({
    row: 'front',
    column: 'right',
    falls: 1,
    total: 1,
  })
  expect(weakestCell(cells)).toBe(cells[0])
  expect(weakestCell(cellsOf(FALLS.slice(0, 2), []))).toBeNull()
  // The line itself still belongs to the court (DE: die Linie gehört zum Feld).
  expect(cellsOf([fall('5', 9, 9)], [])[8].falls).toBe(1)
})

it('blames nobody when no player was seen', () => {
  expect(byPlayer(FALLS, HELD, 2)).toEqual([
    { team_id: 'a', number: 7, held: 1, near: 2, far: 0 },
    { team_id: 'a', number: 9, held: 1, near: 0, far: 0 },
    { team_id: 'a', number: null, held: 0, near: 0, far: 1 },
  ])
})

it('shows who stood where and opens the moment', async () => {
  vi.spyOn(defenceApi, 'event').mockResolvedValue({
    event_id: 'e',
    falls: FALLS,
    held: HELD,
    near_m: 2,
  })
  const onWatch = vi.fn()
  render(
    <Providers>
      <DefenceView eventId="e" part="" teams={TEAMS} onWatch={onWatch} onShowPlayer={() => {}} />
    </Providers>,
  )
  const list = await screen.findByRole('list', { name: "М'ячі, що впали" })
  expect(within(list).getAllByRole('listitem')).toHaveLength(4)
  expect(screen.getByText('у глибині ліворуч')).toBeInTheDocument()
  expect(screen.getByText(/Приблизних місць: 1 з 4/)).toBeInTheDocument()
  const map = screen.getByRole('group', { name: "Де впав м'яч: 4" })
  expect(within(map).getByText('3 з 4')).toBeInTheDocument()

  const row = within(list).getAllByRole('button', {
    name: /найближче №7, 1,2 м/,
  })[0]
  fireEvent.click(row)
  expect(row).toHaveAttribute('aria-pressed', 'true')
  expect(within(map).getByText('A3')).toBeInTheDocument()
  fireEvent.click(row)
  expect(within(map).queryByText('A3')).not.toBeInTheDocument()

  fireEvent.click(within(list).getAllByRole('button', { name: 'Дивитись момент 1:05' })[0])
  expect(onWatch).toHaveBeenCalledWith('v', 63)

  fireEvent.click(screen.getByRole('button', { name: 'Після подачі' }))
  expect(within(list).getAllByRole('listitem')).toHaveLength(1)
  expect(within(list).getByText('гравців не видно')).toBeInTheDocument()
})
