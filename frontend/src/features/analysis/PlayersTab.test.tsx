import { useState } from 'react'

import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import {
  actionsApi,
  eventsApi,
  heatmapApi,
  measuresApi,
  scoreApi,
  statsApi,
  teamsApi,
  videosApi,
  type Event,
  type EventScore,
  type PlayerActions,
  type PlayerStats,
  type Team,
} from '@/lib/api'

import { PlayersTab } from './PlayersTab'

const player = (team_id: string, number: number, distance_m: number): PlayerStats => ({
  key: `player:${team_id}:${number}`,
  label: `№${number}`,
  team_id,
  number,
  sources: [],
  visible_s: 600,
  estimated_s: 0,
  distance_m,
  distance_per_min: distance_m / 10,
  avg_speed_mps: 1,
  max_speed_mps: 5,
  sprints: 4,
  zones_pct: { 1: 0.25, 2: 0.75 },
})

beforeEach(() => {
  const players = [
    player('a', 7, 300),
    player('a', 3, 200),
    player('b', 5, 900),
    player('b', 4, 400),
  ]
  vi.spyOn(statsApi, 'event').mockResolvedValue({
    event_id: 'e',
    videos: 1,
    players: Object.fromEntries(players.map((item) => [item.key, item])),
  })
  vi.spyOn(actionsApi, 'event').mockResolvedValue({
    event_id: 'e',
    players: [{ team_id: 'a', number: 7, points: 6, errors: 1, aces: 2 } as PlayerActions],
    unknown_points: 0,
    auto: 0,
  })
  vi.spyOn(scoreApi, 'event').mockResolvedValue({ rallies: [], sets: [] } as unknown as EventScore)
  vi.spyOn(videosApi, 'list').mockResolvedValue([])
  vi.spyOn(measuresApi, 'event').mockResolvedValue({
    event_id: 'e',
    players: {
      'player:a:7': {
        key: 'player:a:7',
        team_id: 'a',
        number: 7,
        label: '№7',
        jumps: {
          count: 2,
          average: 0.55,
          moments: [
            { video_id: 'v', t_s: 75.5, value: 0.624, error: 0.08 },
            { video_id: 'v', t_s: 20, value: 0.476, error: 0.07 },
          ],
        },
        serves: null,
      },
    },
    outdated: ['old'],
  })
  vi.spyOn(heatmapApi, 'get').mockResolvedValue({ heatmap: [[0]] })
  vi.spyOn(eventsApi, 'get').mockResolvedValue({ team_a_id: 'a', team_b_id: 'b' } as Event)
  vi.spyOn(teamsApi, 'list').mockResolvedValue([
    { id: 'a', name: 'Гості', color_primary: '#ff0000' },
    { id: 'b', name: 'Наші', color_primary: '#0000ff', is_mine: true },
  ] as Team[])
})

const watch = vi.fn()

function Harness() {
  const [key, setKey] = useState<string | null>(null)
  return (
    <Providers>
      <MemoryRouter>
        <PlayersTab
          eventId="e"
          part=""
          onPartChange={() => {}}
          view=""
          onViewChange={() => {}}
          playerKey={key}
          onPlayerChange={setKey}
          onOpenVideos={() => {}}
          onOpenRallies={() => {}}
          onWatch={watch}
        />
      </MemoryRouter>
    </Providers>
  )
}

const order = () => screen.getAllByRole('button', { name: /^№/ }).map((item) => item.textContent)

it('groups by team, the own one first, and sorts inside the groups', async () => {
  render(<Harness />)
  await screen.findByText('Наші')
  expect(order()).toEqual(['№4', '№5', '№3', '№7'])
  const distance = screen.getByRole('button', { name: 'Дистанція, м' })
  fireEvent.click(distance)
  expect(order()).toEqual(['№5', '№4', '№7', '№3'])
  expect(distance.closest('th')).toHaveAttribute('aria-sort', 'descending')
  fireEvent.click(distance)
  expect(order()).toEqual(['№4', '№5', '№3', '№7'])
  fireEvent.click(distance)
  expect(distance.closest('th')).toHaveAttribute('aria-sort', 'none')
})

it('opens movement, actions and zones of a player under the row, and closes them', async () => {
  render(<Harness />)
  await screen.findByText('Гості')
  fireEvent.click(await screen.findByRole('button', { name: '№7' }))
  const card = within(screen.getByRole('region', { name: '№7 · Гості' }))
  expect(card.getByText('18,0 км/год')).toBeVisible()
  expect(card.getByText('Ейси').nextSibling).toHaveTextContent('2')
  expect(card.getByText('Зона 2').nextSibling).toHaveTextContent('75 %')
  expect(card.getByRole('link', { name: 'Профіль за сезон' })).toHaveAttribute(
    'href',
    '/teams/a/players/7',
  )
  fireEvent.click(screen.getByRole('button', { name: '№7' }))
  expect(screen.queryByRole('region', { name: '№7 · Гості' })).toBeNull()
})

it('shows jumps as estimates and opens the moment in the video', async () => {
  render(<Harness />)
  const column = await screen.findByRole('button', { name: 'Стрибок, см' })
  // Nobody has a measured serve, so there is no column for it.
  expect(screen.queryByRole('button', { name: 'Подача, км/год' })).toBeNull()
  fireEvent.click(column)
  expect(order()).toEqual(['№4', '№5', '№7', '№3'])
  fireEvent.click(screen.getByRole('button', { name: '№7' }))
  const card = within(screen.getByRole('region', { name: '№7 · Гості' }))
  expect(card.getByText('≈ 62 см')).toBeVisible()
  expect(card.getByText('± 8 см')).toBeVisible()
  expect(card.getByText('оцінка')).toBeVisible()
  expect(card.queryByText('Найшвидша подача')).toBeNull()
  fireEvent.click(card.getByRole('button', { name: '62 см, дивитися з 1:14' }))
  expect(watch).toHaveBeenCalledWith('v', 74)
  expect(screen.getByText(/Обробити ще раз/)).toBeVisible()
})
