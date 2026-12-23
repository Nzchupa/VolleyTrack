import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '@/i18n'
import { ralliesApi, teamsApi } from '@/lib/api'

import { Timeline } from './Timeline'

const rally = (id: string, frame_start: number, frame_end: number) => ({
  id,
  frame_start,
  frame_end,
  point_team_id: null,
})

const show = (currentTime: number) =>
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Timeline videoId="v" fps={10} currentTime={currentTime} durationS={100} onSeek={() => {}} />
    </QueryClientProvider>,
  )

describe('Timeline', () => {
  beforeEach(() => {
    vi.spyOn(teamsApi, 'list').mockResolvedValue([])
    vi.spyOn(ralliesApi, 'list').mockResolvedValue([
      rally('late', 500, 600),
      rally('early', 100, 200),
    ] as never)
    vi.spyOn(ralliesApi, 'remove').mockResolvedValue(undefined as never)
  })
  afterEach(() => vi.restoreAllMocks())

  it('deletes the rally under the playhead only after a confirmation', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    show(55)
    expect(await screen.findByText('Розіграш 2 · 0:50–1:00')).toBeVisible()
    const button = screen.getByRole('button', { name: 'Видалити розіграш' })
    fireEvent.click(button)
    expect(ralliesApi.remove).not.toHaveBeenCalled()

    confirm.mockReturnValue(true)
    fireEvent.click(button)
    await waitFor(() => expect(ralliesApi.remove).toHaveBeenCalledWith('late'))
  })

  it('offers no deletion between rallies', async () => {
    show(30)
    await waitFor(() => expect(ralliesApi.list).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: 'Видалити розіграш' })).toBeNull()
  })
})
