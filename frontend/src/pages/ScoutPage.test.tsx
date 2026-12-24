import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { findingsOf } from '@/features/scout/findings'
import { scoutApi, teamsApi, type Reception, type ScoutEvent, type Shot, type Team } from '@/lib/api'

import ScoutPage from './ScoutPage'

let id = 0
const moment = (video: string, number: number | null) => ({
  id: String((id += 1)),
  video_id: video,
  rally_id: 'r',
  t_s: 65,
  team_id: 'b',
  number,
  source: 'auto' as const,
  confidence: 0.9,
  from: { x_m: 1, y_m: 8 },
  to: { x_m: 8, y_m: 16 },
})
const attack = (video: string, number: number | null, rest: Partial<Shot> = {}): Shot => ({
  ...moment(video, number),
  kind: 'attack',
  result: 'point',
  zone: 5,
  speed_mps: 15,
  phase: 'counter',
  pass_quality: null,
  setter: { number: 1 },
  ...rest,
})
const reception = (number: number, quality: Reception['quality'], x_m: number): Reception => ({
  ...moment('v1', number),
  from: { x_m, y_m: 3 },
  quality,
})
const times = <Item,>(count: number, make: () => Item) => Array.from({ length: count }, make)
const event = (no: number, rest: Partial<ScoutEvent>): ScoutEvent => ({
  event_id: `e${no}`,
  title: `Матч ${no}`,
  date: `2026-12-0${no}`,
  kind: 'match',
  opponent: 'Наші',
  shots: [],
  receptions: [],
  serve: { won: 0, of: 0 },
  receive: { won: 0, of: 0 },
  ...rest,
})
const EVENTS = [
  event(1, {
    shots: [
      ...times(6, () => attack('v1', 7)),
      ...times(2, () => attack('v1', 7, { result: 'error', zone: null })),
      ...times(2, () => attack('v1', 9, { from: { x_m: 8, y_m: 8 }, zone: 1 })),
    ],
    receptions: [...times(5, () => reception(4, 1, 1)), ...times(5, () => reception(2, 3, 8))],
    receive: { won: 4, of: 10 },
  }),
  event(2, { shots: times(3, () => attack('v2', 9, { kind: 'serve', zone: 6 })) }),
  event(3, {}),
]

function Where() {
  const { pathname, search } = useLocation()
  return <output>{pathname + search}</output>
}

const show = (url = '/teams/b/scout') =>
  render(
    <Providers>
      <MemoryRouter initialEntries={[url]}>
        <Routes>
          <Route path="/teams/:teamId/scout" element={<ScoutPage />} />
          <Route path="*" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </Providers>,
  )

beforeEach(() => {
  vi.spyOn(teamsApi, 'list').mockResolvedValue([
    { id: 'b', name: 'Гості', color_primary: '#0000ff' },
  ] as Team[])
  vi.spyOn(scoutApi, 'team').mockResolvedValue({ team_id: 'b', team: 'Гості', events: EVENTS })
})

it('says what stands out, only where there is enough to go by', () => {
  expect(findingsOf(EVENTS)).toEqual({
    attacker: { value: 7, count: 8, of: 10, efficiency: 0.5 },
    attackSide: { value: 'left', count: 8, of: 10 },
    // Two attacks have no zone, eight are too few.
    attackZone: null,
    passes: null,
    pair: { setter: 1, attacker: 7, count: 8 },
    serveZone: null,
    receiver: { value: 4, average: 1, rated: 5 },
    receiveZone: { value: 5, average: 1, rated: 5 },
    serve: null,
    receive: { won: 4, of: 10 },
  })
})

it('shows the team over its matches and opens a moment in the right one', async () => {
  show()
  expect(await screen.findByText(/Найбільше атакує №7: 8 з 10 атак \(80 %\)/)).toBeVisible()
  expect(screen.getByText(/Без знайдених дій.*«Матч 3»/)).toBeVisible()
  expect(screen.getByText(/23 з 23/)).toBeVisible()

  fireEvent.click(screen.getByRole('button', { name: '№1 → №7' }))
  const [moments] = screen
    .getAllByRole('list', { name: 'Список' })
    .filter((list) => list.closest('table'))
  expect(within(moments).getAllByRole('button')).toHaveLength(8)
  fireEvent.click(within(moments).getAllByRole('button')[0])
  expect(await screen.findByText('/events/e1?tab=videos&video=v1&t=63.0')).toBeVisible()
})

it('leaves out matches that are not chosen', async () => {
  show()
  const second = await screen.findByRole('button', { name: /02\.12\.2026/ })
  fireEvent.click(second)
  expect(second).toHaveAttribute('aria-pressed', 'true')
  expect(screen.getByText(/Даних поки замало/)).toBeVisible()
  fireEvent.click(second)
  expect(screen.getByRole('button', { name: 'Усі матчі (2)' })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
})
