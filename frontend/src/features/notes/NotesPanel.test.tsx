import { useRef } from 'react'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '@/i18n'
import { ConfirmHost } from '@/components/ConfirmHost'
import type { PlayerControls } from '@/features/player/VideoPlayer'
import { notesApi, type Note } from '@/lib/api'

import { NotesPanel } from './NotesPanel'

const video = { playing: true, time: 12.34 }
const controls: PlayerControls = {
  time: () => video.time,
  playing: () => video.playing,
  play: () => void (video.playing = true),
  pause: () => void (video.playing = false),
}
const note = (id: string, changes: Partial<Note> = {}): Note => ({
  id, video_id: 'v', video: 'a.mp4', fps: 10, frame_idx: 50, text: `text ${id}`, rally_id: null, rally_no: null, ...changes,
})
const onSeek = vi.fn()

function Harness() {
  return (
    <>
      <NotesPanel eventId="e" videoId="v" fps={10} player={useRef(controls)} onSeek={onSeek} />
      <ConfirmHost />
    </>
  )
}

const field = () => screen.getByRole('textbox')

describe('NotesPanel', () => {
  beforeEach(() => {
    video.playing = true
    vi.spyOn(notesApi, 'event').mockResolvedValue([
      note('one', { rally_id: 'r', rally_no: 3 }),
      note('other', { video_id: 'w' }),
    ])
    vi.spyOn(notesApi, 'create').mockResolvedValue({ id: 'new' })
    vi.spyOn(notesApi, 'update').mockResolvedValue({ id: 'one' })
    vi.spyOn(notesApi, 'remove').mockResolvedValue(undefined)
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Harness />
      </QueryClientProvider>,
    )
  })
  afterEach(() => vi.restoreAllMocks())

  it('stops the video for a note at that moment and plays on after saving', async () => {
    fireEvent.keyDown(document.body, { code: 'KeyN' })
    expect(video.playing).toBe(false)
    expect(screen.getByText('Нотатка до 0:12')).toBeVisible()
    fireEvent.change(field(), { target: { value: '  Пізно на блок ' } })
    fireEvent.keyDown(field(), { key: 'Enter', shiftKey: true })
    expect(notesApi.create).not.toHaveBeenCalled()
    fireEvent.keyDown(field(), { key: 'Enter' })
    await waitFor(() => expect(notesApi.create).toHaveBeenCalledWith('v', 123, 'Пізно на блок'))
    await waitFor(() => expect(video.playing).toBe(true))
    expect(screen.queryByRole('textbox')).toBeNull()
  })

  it('keeps the text when saving fails', async () => {
    vi.mocked(notesApi.create).mockRejectedValue(new Error('offline'))
    fireEvent.keyDown(document.body, { code: 'KeyN' })
    fireEvent.change(field(), { target: { value: 'Важливо' } })
    fireEvent.keyDown(field(), { key: 'Enter' })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Зберегти' })).toBeEnabled())
    expect(field()).toHaveValue('Важливо')
  })

  it('lists the notes of this video, jumps to them, edits and deletes', async () => {
    fireEvent.click(await screen.findByRole('button', { name: 'Перейти до 0:05' }))
    expect(onSeek).toHaveBeenCalledWith(5)
    expect(screen.getByText(/text one/)).toHaveTextContent('text one · розіграш 3')
    expect(screen.queryByText(/text other/)).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Змінити нотатку 0:05' }))
    fireEvent.change(field(), { target: { value: 'Краще' } })
    fireEvent.click(screen.getByRole('button', { name: 'Зберегти' }))
    await waitFor(() => expect(notesApi.update).toHaveBeenCalledWith('one', 'Краще'))
    await waitFor(() => expect(screen.queryByRole('textbox')).toBeNull())

    fireEvent.click(screen.getByRole('button', { name: 'Видалити нотатку 0:05' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Видалити' }))
    await waitFor(() => expect(vi.mocked(notesApi.remove).mock.calls[0][0]).toBe('one'))
  })
})
