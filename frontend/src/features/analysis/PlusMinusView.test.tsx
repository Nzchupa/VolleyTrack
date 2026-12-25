import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { eventsApi, onCourtApi, teamsApi, type CourtRally, type Event, type Team } from '@/lib/api'

import { PlusMinusView } from './PlusMinusView'

const watch = vi.fn()
const openRallies = vi.fn()

const rally = (index: number, setNo: number, winner: string | null, sixth: number): CourtRally => ({
  id: `r${index}`,
  video_id: 'v',
  t_s: index * 60,
  set_no: setNo,
  points_after: [index, 0],
  point_team_id: winner,
  replayed: false,
  lineups: {
    a: { numbers: [1, 2, 3, 4, 5, sixth], full: true },
    b: { numbers: [], full: false },
  },
})

beforeEach(() => {
  vi.spyOn(eventsApi, 'get').mockResolvedValue({ team_a_id: 'a', team_b_id: 'b' } as Event)
  vi.spyOn(teamsApi, 'list').mockResolvedValue([
    { id: 'a', name: 'Наші', color_primary: '#ff0000', is_mine: true },
    { id: 'b', name: 'Гості', color_primary: '#0000ff' },
  ] as Team[])
  vi.spyOn(onCourtApi, 'event').mockResolvedValue({
    event_id: 'e',
    teams: ['a', 'b'],
    rallies: [
      // Set 1: 9 of 12 won with № 6. Set 2: 3 of 10 won with № 7, one rally without a winner.
      ...Array.from({ length: 12 }, (_, i) => rally(i, 1, i < 9 ? 'a' : 'b', 6)),
      ...Array.from({ length: 10 }, (_, i) => rally(12 + i, 2, i < 3 ? 'a' : 'b', 7)),
      rally(22, 2, null, 7),
    ],
  })
})

const show = (part = '') =>
  render(
    <Providers>
      <PlusMinusView eventId="e" part={part} onOpenRallies={openRallies} onWatch={watch} />
    </Providers>,
  )
const rowOf = async (name: string) => (await screen.findByRole('button', { name })).closest('tr')!

it('shows plus-minus with and without a player, and the rallies behind it', async () => {
  show()
  const cells = within(await rowOf('№6')).getAllByRole('cell')
  expect(cells.map((cell) => cell.textContent)).toEqual([
    '№6',
    '12',
    '+6',
    '75 %9:3',
    '30 %3:7',
    '+45',
  ])
  expect(within(await rowOf('№7')).getByText('−4')).toBeVisible()
  // Always on the court: there is nothing to compare with.
  expect(within(await rowOf('№1')).getAllByText('—')).toHaveLength(2)
  fireEvent.click(screen.getByRole('button', { name: '№6' }))
  const list = within(screen.getByRole('list', { name: 'Розіграші з цими гравцями' }))
  expect(list.getAllByRole('button')).toHaveLength(12)
  expect(list.getAllByText('Склад: 1, 2, 3, 4, 5, 6')).toHaveLength(12)
  fireEvent.click(list.getAllByRole('button')[1])
  expect(watch).toHaveBeenCalledWith('v', 60)
  fireEvent.click(screen.getByRole('button', { name: 'Вказати переможців' }))
  expect(openRallies).toHaveBeenCalled()
})

it('ranks the groups, and only within the chosen set', async () => {
  const { unmount } = show()
  fireEvent.click(await screen.findByRole('button', { name: 'Уся шістка' }))
  const sixes = () => screen.getAllByRole('button', { name: /^№\d( №\d){5}$/ })
  expect(sixes().map((item) => item.textContent)).toEqual([
    '№1 №2 №3 №4 №5 №6',
    '№1 №2 №3 №4 №5 №7',
  ])
  unmount()
  show('set:2')
  fireEvent.click(await screen.findByRole('button', { name: 'Уся шістка' }))
  expect(sixes()).toHaveLength(1)
  expect(screen.queryByRole('button', { name: '№6' })).toBeNull()
})

it('says what is missing when no rally has a winner', async () => {
  vi.mocked(onCourtApi.event).mockResolvedValue({
    event_id: 'e',
    teams: ['a', 'b'],
    rallies: [rally(0, 1, null, 6)],
  })
  show()
  expect(await screen.findByText(/хто виграв очко/)).toBeVisible()
})
