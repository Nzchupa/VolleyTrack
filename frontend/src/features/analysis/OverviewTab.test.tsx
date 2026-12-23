import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import {
  actionsApi,
  eventsApi,
  scoreApi,
  statsApi,
  teamsApi,
  type Event,
  type EventScore,
  type PlayerActions,
  type PlayerStats,
  type Team,
} from '@/lib/api'

import { OverviewTab } from './OverviewTab'

it('shows score, best own player and what is still missing', async () => {
  const rally = (id: string, winner: string | null) => ({
    id,
    set_no: 1,
    point_team_id: winner,
    points_after: [1, 0],
    serving_team_id: 'a',
  })
  vi.spyOn(eventsApi, 'get').mockResolvedValue({ team_a_id: 'a', team_b_id: 'b' } as Event)
  vi.spyOn(teamsApi, 'list').mockResolvedValue([
    { id: 'a', name: 'Наші', is_mine: true, color_primary: '#000000' },
    { id: 'b', name: 'Гості', color_primary: '#000000' },
  ] as Team[])
  vi.spyOn(scoreApi, 'event').mockResolvedValue({
    team_a_id: 'a',
    team_b_id: 'b',
    rallies: [rally('r1', 'a'), rally('r2', null)],
    sets: [{ set_no: 1, points: [1, 0], winner_team_id: null, finished: false }],
    sets_won: [0, 0],
  } as unknown as EventScore)
  vi.spyOn(statsApi, 'event').mockResolvedValue({
    event_id: 'e',
    videos: 1,
    players: {
      'player:a:7': {
        key: 'player:a:7',
        team_id: 'a',
        number: 7,
        visible_s: 60,
        estimated_s: 0,
        distance_m: 120,
        max_speed_mps: 5,
      } as PlayerStats,
    },
  })
  vi.spyOn(actionsApi, 'event').mockResolvedValue({
    event_id: 'e',
    players: [
      {
        team_id: 'a',
        number: 7,
        points: 2,
        attacks: 0,
        aces: 1,
        attack_points: 1,
        block_points: 0,
        errors: 0,
      },
      {
        team_id: 'b',
        number: 9,
        points: 5,
        attacks: 9,
        aces: 0,
        attack_points: 5,
        block_points: 0,
        errors: 0,
      },
    ] as PlayerActions[],
    unknown_points: 0,
    auto: 0,
  })
  const showPlayer = vi.fn()
  const openRallies = vi.fn()
  render(
    <Providers>
      <OverviewTab
        eventId="e"
        part=""
        onPartChange={() => {}}
        onOpenVideos={() => {}}
        onOpenRallies={openRallies}
        onWatch={() => {}}
        onShowPlayer={showPlayer}
      />
    </Providers>,
  )
  fireEvent.click(await screen.findByRole('button', { name: /Виграні очки/ }))
  expect(showPlayer).toHaveBeenCalledWith('player:a:7')
  expect(screen.queryByText('№9')).toBeNull()
  expect(screen.getByText('1 з 1 (100 %)')).toBeVisible()
  expect(screen.getByText(/без указаного переможця: 1 з 2/)).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: 'Вказати переможців' }))
  expect(openRallies).toHaveBeenCalled()
})
