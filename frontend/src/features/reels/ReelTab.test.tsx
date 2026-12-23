import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '@/i18n'
import { eventsApi, notesApi, reelsApi, scoreApi, teamsApi, videosApi } from '@/lib/api'

import type { ReelMode } from './mode'
import { ReelTab } from './ReelTab'
import { bestRallies, reelLength, reelRows } from './reelRows'

const rally = (id: string, video_id: string, second: number) => ({
  id, video_id, fps: 10, frame_start: second * 10, frame_end: second * 10 + 50, set_no: 1, points_after: [1, 0], point_team_id: 'a',
})
const note = (id: string, video_id: string, second: number, rally_id: string | null) => ({
  id, video_id, fps: 10, frame_idx: second * 10, text: `Текст ${id}`, rally_id,
})

const action = (id: string, second: number, kind: string, number: number | null, more = {}) => ({
  id, video_id: 'v', frame_idx: second * 10, kind, team_id: 'a', number, rally_id: 'r1', source: 'auto', confidence: 0.9, won: false, ...more,
})
const highlights = {
  rallies: [
    { id: 'r1', score: 1, length_s: 5, reasons: [] },
    { id: 'r2', score: 4, length_s: 5, reasons: ['long', 'block'] },
    { id: 'r3', score: 9, length_s: 5, reasons: ['ace'] },
  ],
  actions: [
    action('s', 10, 'serve', 4),
    action('x', 12, 'attack', 7, { confidence: 0.4 }),
    action('y', 14, 'tip', 7, { won: true }),
    action('z', 14, 'attack', 9, { team_id: 'b' }),
  ],
}

function show(mode: ReelMode, playerKey: string | null = null) {
  const onWatch = vi.fn()
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ReelTab
        eventId="e"
        mode={mode}
        onModeChange={() => {}}
        playerKey={playerKey}
        onPlayerChange={() => {}}
        onOpenVideos={() => {}}
        onWatch={onWatch}
      />
    </QueryClientProvider>,
  )
  return onWatch
}

const boxes = () =>
  within(screen.getAllByRole('list')[0])
    .getAllByRole('checkbox')
    .map((box) => box.getAttribute('aria-label'))

describe('ReelTab', () => {
  beforeEach(() => {
    vi.spyOn(videosApi, 'list').mockResolvedValue([
      { id: 'w', order_index: 1, media_deleted: true },
      { id: 'v', order_index: 0, media_deleted: false, fps: 10 },
    ] as never)
    vi.spyOn(scoreApi, 'event').mockResolvedValue({
      team_a_id: 'a',
      team_b_id: 'b',
      rallies: [rally('r1', 'v', 10), rally('r2', 'v', 100), rally('r3', 'w', 5)],
    } as never)
    vi.spyOn(notesApi, 'event').mockResolvedValue([
      note('n1', 'v', 60, null),
      note('n2', 'v', 102, 'r2'),
    ] as never)
    vi.spyOn(teamsApi, 'list').mockResolvedValue([
      { id: 'a', name: 'Ми', is_mine: true },
      { id: 'b', name: 'Ви' },
    ] as never)
    vi.spyOn(eventsApi, 'get').mockResolvedValue({ team_a_id: 'a', team_b_id: 'b' } as never)
    vi.spyOn(reelsApi, 'highlights').mockResolvedValue(highlights as never)
    vi.spyOn(reelsApi, 'list').mockResolvedValue([])
    vi.spyOn(reelsApi, 'create').mockResolvedValue({ id: 'x' } as never)
  })
  afterEach(() => vi.restoreAllMocks())

  it('lists rallies and moments in the order of play and saves the chosen ones', async () => {
    const onWatch = show('manual')
    await screen.findByRole('checkbox', { name: 'Розіграш 1' })
    const names = screen.getAllByRole('checkbox').map((box) => box.getAttribute('aria-label'))
    expect(names.slice(0, 4)).toEqual(['Розіграш 1', 'Момент 1:00', 'Розіграш 2', 'Розіграш 3'])
    // The file of the third rally is gone.
    expect(screen.getByRole('checkbox', { name: 'Розіграш 3' })).toBeDisabled()
    const create = screen.getByRole('button', { name: 'Зібрати відео' })
    expect(create).toBeDisabled()

    fireEvent.click(screen.getByRole('button', { name: 'Усі' }))
    expect(screen.getByText(/^Вибрано: 3/)).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'З нотатками' }))
    fireEvent.click(create)
    await waitFor(() =>
      expect(reelsApi.create).toHaveBeenCalledWith(
        'e',
        expect.objectContaining({ rally_ids: ['r2'], note_ids: ['n1'], captions: true }),
      ),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Дивитися: Момент 1:00' }))
    expect(onWatch).toHaveBeenCalledWith('v', 60)
  })
  it('takes the best rallies with a file, says why, and lets the owner drop one', async () => {
    show('best')
    await screen.findByRole('checkbox', { name: 'Розіграш 2' })
    // Rally 3 is rated best, but its video is gone.
    expect(boxes()).toEqual(['Розіграш 1', 'Розіграш 2'])
    expect(screen.getByText('довгий, виграшний блок')).toBeVisible()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Розіграш 1' }))
    fireEvent.click(screen.getByRole('button', { name: 'Зібрати відео' }))
    await waitFor(() =>
      expect(reelsApi.create).toHaveBeenCalledWith(
        'e',
        expect.objectContaining({ rally_ids: ['r2'], note_ids: [], action_ids: [] }),
      ),
    )
    // Nobody of the other team won a rally.
    fireEvent.change(screen.getByLabelText('Чиї очки'), { target: { value: 'b' } })
    expect(screen.getByText(/^Таких розіграшів немає/)).toBeVisible()
  })

  it('cuts the attacks of a player, tips included', async () => {
    const onWatch = show('player')
    // Without a choice: the best attacker of the owner's team.
    await screen.findByRole('checkbox', { name: 'Атака №7, 0:12' })
    expect(boxes()).toEqual(['Атака №7, 0:12', 'Скидка №7, 0:14'])
    expect(screen.getByText(/авто, не певно/)).toBeVisible()
    // 8–15 s and 10–17 s are one piece of 9 s.
    expect(screen.getByText(/^Вибрано: 2, приблизно 0:09/)).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Дивитися: Атака №7, 0:12' }))
    expect(onWatch).toHaveBeenCalledWith('v', 8)
    fireEvent.click(screen.getByLabelText('Лише ті, що дали очко'))
    fireEvent.click(screen.getByRole('button', { name: 'Зібрати відео' }))
    await waitFor(() =>
      expect(reelsApi.create).toHaveBeenCalledWith(
        'e',
        expect.objectContaining({ rally_ids: [], action_ids: ['y'] }),
      ),
    )
  })

  it('shows all actions of the team in the address', async () => {
    show('player', 'player:a:all')
    fireEvent.click(await screen.findByRole('button', { name: 'Усі дії' }))
    expect(boxes()).toEqual(['Подача №4, 0:10', 'Атака №7, 0:12', 'Скидка №7, 0:14'])
  })
})

describe('bestRallies', () => {
  it('keeps the order of play and counts a shared moment once', () => {
    const videos = [{ id: 'v', order_index: 0, media_deleted: false }] as never
    const rows = reelRows(videos, [rally('r1', 'v', 10), rally('r2', 'v', 16), rally('r3', 'v', 90)] as never, [])
    const best = bestRallies(rows, highlights.rallies as never, 2, '')
    expect(best.map((row) => row.id)).toEqual(['r2', 'r3'])
    // 9–17 s and 15–23 s.
    expect(reelLength(rows.slice(0, 2))).toBe(14)
  })
})
