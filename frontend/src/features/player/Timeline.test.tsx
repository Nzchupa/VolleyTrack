import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ConfirmHost } from '@/components/ConfirmHost'
import '@/i18n'
import { ralliesApi, teamsApi } from '@/lib/api'

import { Timeline } from './Timeline'

const rally = (id: string, frame_start: number, frame_end: number) => ({
  id,
  frame_start,
  frame_end,
  point_team_id: null,
})

const client = new QueryClient()
const at = (currentTime: number) => (
  <QueryClientProvider client={client}>
    <Timeline videoId="v" fps={10} currentTime={currentTime} durationS={100} onSeek={() => {}} />
    <ConfirmHost />
  </QueryClientProvider>
)
const show = (currentTime: number) => {
  client.clear()
  return render(at(currentTime))
}

describe('Timeline', () => {
  beforeEach(() => {
    vi.spyOn(teamsApi, 'list').mockResolvedValue([])
    vi.spyOn(ralliesApi, 'list').mockResolvedValue([
      rally('late', 500, 600),
      rally('early', 100, 200),
    ] as never)
    vi.spyOn(ralliesApi, 'update').mockResolvedValue({ id: 'late', video_id: 'v' } as never)
    vi.spyOn(ralliesApi, 'remove').mockResolvedValue(undefined as never)
  })
  afterEach(() => vi.restoreAllMocks())

  it('deletes the rally under the playhead only after a confirmation', async () => {
    show(55)
    expect(await screen.findByText('Розіграш 2 · 0:50–1:00')).toBeVisible()
    const button = screen.getByRole('button', { name: 'Видалити розіграш' })
    fireEvent.click(button)
    fireEvent.click(await screen.findByRole('button', { name: 'Скасувати' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(ralliesApi.remove).not.toHaveBeenCalled()

    fireEvent.click(button)
    fireEvent.click(await screen.findByRole('button', { name: 'Видалити' }))
    await waitFor(() => expect(ralliesApi.remove).toHaveBeenCalledWith('late'))
  })

  it('offers no deletion between rallies', async () => {
    show(30)
    await waitFor(() => expect(ralliesApi.list).toHaveBeenCalled())
    expect(screen.queryByRole('button', { name: 'Видалити розіграш' })).toBeNull()
  })

  it('moves the end to the playhead, also after the rally is over', async () => {
    const { rerender } = show(15)
    expect(await screen.findByText('Розіграш 1 · 0:10–0:20')).toBeVisible()
    rerender(at(23))
    expect(screen.getByRole('button', { name: 'Почати тут' })).toBeDisabled()
    fireEvent.click(screen.getByRole('button', { name: 'Закінчити тут' }))
    await waitFor(() => expect(ralliesApi.update).toHaveBeenCalledWith('early', { frame_end: 230 }))
  })

  it('moves a border with the arrow keys and saves on release', async () => {
    show(55)
    const start = await screen.findByRole('slider', { name: 'Початок розіграшу' })
    expect(start).toHaveAttribute('aria-valuetext', '0:50,0')
    fireEvent.keyDown(start, { key: 'ArrowLeft', shiftKey: true })
    fireEvent.keyDown(start, { key: 'ArrowRight' })
    expect(start).toHaveAttribute('aria-valuetext', '0:49,1')
    expect(ralliesApi.update).not.toHaveBeenCalled()
    fireEvent.keyUp(start, { key: 'ArrowRight' })
    await waitFor(() => expect(ralliesApi.update).toHaveBeenCalledWith('late', { frame_start: 491 }))
  })

  it('keeps the borders between the neighbours', async () => {
    vi.mocked(ralliesApi.list).mockResolvedValue([
      rally('one', 100, 200),
      rally('two', 210, 300),
    ] as never)
    show(25)
    const start = await screen.findByRole('slider', { name: 'Початок розіграшу' })
    fireEvent.keyDown(start, { key: 'ArrowLeft', shiftKey: true })
    expect(start).toHaveAttribute('aria-valuenow', '201')
  })
})
