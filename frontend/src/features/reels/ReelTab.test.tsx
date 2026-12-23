import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '@/i18n'
import { notesApi, reelsApi, scoreApi, teamsApi, videosApi } from '@/lib/api'

import { ReelTab } from './ReelTab'

const rally = (id: string, video_id: string, second: number) => ({
  id, video_id, fps: 10, frame_start: second * 10, frame_end: second * 10 + 50, set_no: 1, points_after: [1, 0], point_team_id: 'a',
})
const note = (id: string, video_id: string, second: number, rally_id: string | null) => ({
  id, video_id, fps: 10, frame_idx: second * 10, text: `Текст ${id}`, rally_id,
})

describe('ReelTab', () => {
  beforeEach(() => {
    vi.spyOn(videosApi, 'list').mockResolvedValue([
      { id: 'w', order_index: 1, media_deleted: true },
      { id: 'v', order_index: 0, media_deleted: false },
    ] as never)
    vi.spyOn(scoreApi, 'event').mockResolvedValue({
      rallies: [rally('r1', 'v', 10), rally('r2', 'v', 100), rally('r3', 'w', 5)],
    } as never)
    vi.spyOn(notesApi, 'event').mockResolvedValue([
      note('n1', 'v', 60, null),
      note('n2', 'v', 102, 'r2'),
    ] as never)
    vi.spyOn(teamsApi, 'list').mockResolvedValue([{ id: 'a', name: 'Ми' }] as never)
    vi.spyOn(reelsApi, 'list').mockResolvedValue([])
    vi.spyOn(reelsApi, 'create').mockResolvedValue({ id: 'x' } as never)
  })
  afterEach(() => vi.restoreAllMocks())

  it('lists rallies and moments in the order of play and saves the chosen ones', async () => {
    const onWatch = vi.fn()
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ReelTab eventId="e" onOpenVideos={() => {}} onWatch={onWatch} />
      </QueryClientProvider>,
    )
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
})
