import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { shotsApi, type Reception, type Shot, type Team } from '@/lib/api'

import { ReceptionView } from './ReceptionView'
import { summarise } from './receptions'
import { ShotView } from './ShotView'

const TEAMS = [
  { id: 'a', name: 'Наші', color_primary: '#ff0000' },
  { id: 'b', name: 'Гості', color_primary: '#0000ff' },
] as Team[]

const moment = (id: string, team_id: string, number: number | null) => ({
  id,
  video_id: 'v',
  rally_id: 'r',
  t_s: 65,
  team_id,
  number,
  source: 'auto' as const,
  confidence: 0.9,
  from: { x_m: 1, y_m: 8 },
  to: { x_m: 8, y_m: 16 },
})

const shot = (id: string, team: string, number: number, extra: Partial<Shot>): Shot => ({
  ...moment(id, team, number),
  kind: 'attack',
  result: 'point',
  zone: 5,
  speed_mps: 15,
  phase: null,
  pass_quality: null,
  setter: null,
  ...extra,
})

const reception = (id: string, number: number, quality: Reception['quality']): Reception => ({
  ...moment(id, 'a', number),
  quality,
})

beforeEach(() => {
  vi.spyOn(shotsApi, 'event').mockResolvedValue({
    event_id: 'e',
    shots: [
      shot('1', 'a', 7, {}),
      shot('2', 'a', 7, { result: 'blocked', zone: null }),
      shot('3', 'a', 9, { result: 'played', zone: 1, kind: 'tip' }),
      shot('4', 'a', 9, { result: 'point', from: null, to: null, zone: null }),
      shot('5', 'b', 4, { kind: 'serve', result: 'played' }),
    ],
    receptions: [reception('r1', 7, 3), reception('r2', 7, 0), reception('r3', 9, null)],
    target: { x_m: 6, y_m: 8, perfect_m: 2, good_m: 3.5 },
  })
})

it('shows the attacks of a team or player and opens the moment', async () => {
  const onWatch = vi.fn()
  render(
    <Providers>
      <ShotView eventId="e" part="" teams={TEAMS} onWatch={onWatch} />
    </Providers>,
  )
  const list = await screen.findByRole('list')
  expect(within(list).getAllByRole('button')).toHaveLength(4)
  // Two points, one block, four attacks; one attack has no place on the map.
  expect(screen.getByText('25 %')).toBeInTheDocument()
  expect(screen.getByRole('group', { name: 'Карта атак: 3' })).toBeInTheDocument()
  expect(screen.getByText(/Без місця на карті: 1/)).toBeInTheDocument()

  fireEvent.click(within(list).getAllByRole('button')[0])
  expect(onWatch).toHaveBeenCalledWith('v', 63)

  fireEvent.click(screen.getByRole('button', { name: /^Заблоковано/ }))
  expect(within(list).getAllByRole('button')).toHaveLength(1)
  fireEvent.click(screen.getByRole('button', { name: /^Заблоковано/ }))
  fireEvent.change(screen.getByRole('combobox', { name: 'Гравець' }), { target: { value: '9' } })
  expect(within(list).getAllByRole('button')).toHaveLength(2)

  fireEvent.click(screen.getByRole('button', { name: 'Гості' }))
  expect(screen.getByText(/Атак у цій частині гри не знайдено/)).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Подачі' }))
  expect(screen.getByRole('group', { name: 'Карта подач: 1' })).toBeInTheDocument()
})

it('rates receptions, leaving out those whose next touch was not seen', async () => {
  render(
    <Providers>
      <ReceptionView
        eventId="e"
        part=""
        teams={TEAMS}
        onWatch={() => {}}
        onShowPlayer={() => {}}
      />
    </Providers>,
  )
  const row = (await screen.findByRole('button', { name: '№7' })).closest('tr')!
  expect(within(row).getByText('1,5')).toBeInTheDocument()
  expect(within(row).getByText('50 %')).toBeInTheDocument()
  expect(screen.getByText('2 з 3')).toBeInTheDocument()
  expect(screen.getByText(/Без оцінки: 1/)).toBeInTheDocument()
  expect(summarise([])).toMatchObject({ total: 0, average: null, positive: null })
})
