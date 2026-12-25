import { useImperativeHandle, type Ref } from 'react'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import type { PlayerControls } from '@/features/player/VideoPlayer'
import { ralliesApi, reviewApi, scoreCheckApi, teamsApi, type ScoreCheck, type ScorePlace } from '@/lib/api'

import { ScoreCheckPanel } from './ScoreCheckPanel'

const player: { seek: number; tick: (time: number) => void } = { seek: 0, tick: () => {} }
vi.mock('@/features/player/VideoPlayer', () => ({
  VideoPlayer: (props: {
    controls: Ref<PlayerControls>
    seekTo: { t: number }
    onTimeChange: (time: number) => void
  }) => {
    player.seek = props.seekTo.t
    player.tick = props.onTimeChange
    useImperativeHandle(props.controls, () => ({
      time: () => 0,
      playing: () => false,
      play: () => {},
      pause: () => {},
    }))
    return <video />
  },
}))

const pause: ScorePlace = {
  id: 'missed:v:100',
  kind: 'missed',
  level: 'high',
  reasons: ['pause', 'server'],
  points_before: [3, 2],
  video_id: 'v',
  fps: 10,
  media_deleted: false,
  frame_start: 100,
  frame_end: 500,
  rally_id: null,
  rally_no: 5,
  team_id: 'a',
  found: null,
}
const open: ScorePlace = {
  ...pause,
  id: 'no_winner:v:900',
  kind: 'no_winner',
  reasons: ['no_winner'],
  frame_start: 900,
  frame_end: 950,
  rally_id: 'r9',
  rally_no: 9,
}

const data = (more: Partial<ScoreCheck> = {}): ScoreCheck => ({
  event_id: 'e',
  team_a_id: 'a',
  team_b_id: 'b',
  needs_teams: false,
  rallies: 40,
  real: [[25, 21]],
  sets: [
    {
      set_no: 1,
      real: [25, 21],
      counted: [23, 21],
      missing: [2, 0],
      surplus: [0, 0],
      places: [pause, open],
    },
  ],
  borders_differ: false,
  set_starts: [],
  ...more,
})

describe('ScoreCheckPanel', () => {
  let stored: ScoreCheck
  // One id per test: the query cache outlives a test (DE: der Abfrage-Cache überlebt einen Test).
  let eventId = ''
  let tests = 0

  beforeEach(() => {
    stored = data()
    eventId = `e${(tests += 1)}`
    vi.spyOn(teamsApi, 'list').mockResolvedValue([
      { id: 'b', name: 'Вони', color_primary: '#ef4444' },
      { id: 'a', name: 'Ми', color_primary: '#22c55e' },
    ] as never)
    vi.spyOn(scoreCheckApi, 'event').mockImplementation(async () => stored)
    vi.spyOn(scoreCheckApi, 'save').mockImplementation(async () => (stored = data()))
    vi.spyOn(scoreCheckApi, 'moveSets').mockResolvedValue(data())
    vi.spyOn(ralliesApi, 'create').mockResolvedValue({ id: 'new' } as never)
    vi.spyOn(ralliesApi, 'remove').mockResolvedValue(undefined)
    vi.spyOn(reviewApi, 'answer').mockResolvedValue(undefined)
  })
  afterEach(() => vi.restoreAllMocks())

  const show = () =>
    render(
      <Providers>
        <ScoreCheckPanel eventId={eventId} onClose={() => {}} onWatch={() => {}} />
      </Providers>,
    )
  const button = (name: string | RegExp) => screen.findByRole('button', { name })

  it('compares the entered score', async () => {
    stored = data({ real: [], sets: [] })
    show()
    fireEvent.click(await button('Порівняти'))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Сет 1, очки: Ми'), { target: { value: '25' } })
    fireEvent.change(screen.getByLabelText('Сет 1, очки: Вони'), { target: { value: '21' } })
    fireEvent.click(await button('Порівняти'))
    await waitFor(() => expect(scoreCheckApi.save).toHaveBeenCalledWith(eventId, [[25, 21]]))
    expect(await screen.findByText('бракує: Ми 2')).toBeInTheDocument()
  })

  it('adds a missed rally from marked borders and takes it back', async () => {
    show()
    const ours = await button(/^Ми/)
    expect(player.seek).toBe(9)
    expect(ours).toBeDisabled()
    act(() => player.tick(20.01))
    fireEvent.click(await button('Почався тут'))
    act(() => player.tick(26.01))
    fireEvent.click(await button('Закінчився тут'))
    fireEvent.click(await button(/^Ми/))
    await waitFor(() => expect(ralliesApi.create).toHaveBeenCalledWith('v', 200, 260, 'a'))
    fireEvent.click(await button('Скасувати останню відповідь'))
    await waitFor(() => expect(ralliesApi.remove).toHaveBeenCalledWith('new'))
  })

  it('offers the borders the program noticed', async () => {
    stored.sets[0].places = [{ ...pause, found: { frame_start: 300, frame_end: 350 } }]
    show()
    fireEvent.click(await button(/^Вони/))
    await waitFor(() => expect(ralliesApi.create).toHaveBeenCalledWith('v', 300, 350, 'b'))
  })

  it('goes on to a rally without a winner', async () => {
    show()
    fireEvent.click(await button('Тут розіграшу не було'))
    await screen.findByRole('heading', { name: 'Розіграш №9 без переможця' })
    fireEvent.click(await button(/^Вони/))
    await waitFor(() =>
      expect(reviewApi.answer).toHaveBeenCalledWith('r9', { verdict: 'point', point_team_id: 'b' }),
    )
  })

  it('keeps the place on the screen when a recomputation puts another one first', async () => {
    const client = new QueryClient()
    render(
      <Providers>
        <QueryClientProvider client={client}>
          <ScoreCheckPanel eventId={eventId} onClose={() => {}} onWatch={() => {}} />
        </QueryClientProvider>
      </Providers>,
    )
    await button('Почався тут')
    act(() => player.tick(20.01))
    fireEvent.click(await button('Почався тут'))
    const later = { ...pause, id: 'missed:v:2000', rally_no: 20, frame_start: 2000, frame_end: 2400 }
    stored = data()
    stored.sets[0].places = [later, pause, open]
    await act(() => client.invalidateQueries({ queryKey: ['score-check'] }))
    await waitFor(() => expect(screen.getAllByRole('button', { name: /№20/ })).toHaveLength(1))
    expect(screen.getByText(/Початок: 0:20/)).toBeInTheDocument()
  })

  it('moves the borders of the sets', async () => {
    stored = data({
      borders_differ: true,
      set_starts: [{ rally_no: 41, video_id: 'v', start_s: 900 }],
    })
    show()
    expect(await screen.findByText(/новий сет з розіграшу №41/)).toBeInTheDocument()
    fireEvent.click(await button('Виправити межі сетів'))
    await waitFor(() => expect(scoreCheckApi.moveSets).toHaveBeenCalledWith(eventId))
  })
})
