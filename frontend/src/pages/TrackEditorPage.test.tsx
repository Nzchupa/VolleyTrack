import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import TrackEditorPage from './TrackEditorPage'

function json(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as unknown as Response
}

function track(track_no: number, frame_from: number, frame_to: number, identity: string) {
  return {
    id: `t${track_no}`,
    track_no,
    frame_from,
    frame_to,
    identity,
    hidden: false,
    number: null,
    team_id: null,
    label: identity,
  }
}

describe('TrackEditorPage', () => {
  let posts: { url: string; body: unknown }[]

  beforeEach(async () => {
    posts = []
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      const url = String(input)
      if (init?.method === 'POST') {
        posts.push({ url, body: init.body ? JSON.parse(init.body as string) : null })
        return json({ id: 'e9', op: 'merge', payload: {} })
      }
      if (url.endsWith('/tracks')) {
        return json([track(1, 0, 99, 'A1'), track(2, 50, 160, 'A2'), track(3, 125, 200, 'A1')])
      }
      if (url.endsWith('/track-edits')) {
        return json([{ id: 'e1', op: 'assign', payload: { track_no: 1, number: 7 } }])
      }
      if (url.endsWith('/teams')) {
        return json([{ id: 'team', name: 'Наші', color_primary: '#ffffff', is_mine: true }])
      }
      if (url.endsWith('/videos/v1')) {
        return json({ id: 'v1', fps: 25, duration_s: 10 })
      }
      return json([])
    })
    render(
      <Providers>
        <MemoryRouter initialEntries={['/events/e1/videos/v1/tracks']}>
          <Routes>
            <Route path="/events/:eventId/videos/:videoId/tracks" element={<TrackEditorPage />} />
          </Routes>
        </MemoryRouter>
      </Providers>,
    )
    fireEvent.click(await screen.findByText('#1'))
  })
  afterEach(cleanup)

  it('merges with the chosen track and splits at the chosen frame', async () => {
    const select = await screen.findByLabelText('Це той самий гравець, що й')
    // Track 2 is on screen together with track 1, so it is not offered.
    expect([...select.querySelectorAll('option')].map((o) => o.value)).toEqual(['', '3'])
    fireEvent.change(select, { target: { value: '3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Обʼєднати' }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toEqual({ op: 'merge', payload: { track_nos: [1, 3] } })

    fireEvent.change(screen.getByLabelText(/^Розділити на/), { target: { value: '30' } })
    await waitFor(() => expect(screen.getByRole('button', { name: 'Розділити' })).toBeEnabled())
    fireEvent.click(screen.getByRole('button', { name: 'Розділити' }))
    await waitFor(() => expect(posts).toHaveLength(2))
    expect(posts[1].body).toEqual({ op: 'split', payload: { track_no: 1, frame_idx: 30 } })
  })

  it('undoes the last saved action, also after a page reload', async () => {
    fireEvent.click(await screen.findByRole('button', { name: 'Скасувати: номер' }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].url).toMatch(/\/videos\/v1\/track-edits\/undo-last$/)
  })

  it('assigns on Enter in the number field only', async () => {
    const team = await screen.findByRole('option', { name: 'Наші' })
    fireEvent.change(team.parentElement!, { target: { value: 'team' } })
    const number = screen.getByRole('spinbutton')
    fireEvent.change(number, { target: { value: '7' } })
    fireEvent.keyDown(screen.getByRole('button', { name: 'Видалити' }), { key: 'Enter' })
    fireEvent.keyDown(number, { key: 'ArrowDown' })
    expect(posts).toHaveLength(0)
    expect(screen.getByText(/Вибрано: A1 · #1/)).toBeInTheDocument()
    fireEvent.keyDown(number, { key: 'Enter' })
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toMatchObject({ op: 'assign_slot' })
  })

  it('splits at the frame on screen with S, whatever the keyboard layout', async () => {
    fireEvent.keyDown(document.body, { key: 'і', code: 'KeyS' })
    expect(posts).toHaveLength(0) // the video stands at the track's first frame
    fireEvent.change(screen.getByLabelText('Час відео'), { target: { value: '40' } })
    fireEvent.keyDown(document.body, { key: 'і', code: 'KeyS' })
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].body).toEqual({ op: 'split', payload: { track_no: 1, frame_idx: 40 } })
  })

  it('takes back one change from the journal', async () => {
    fireEvent.click(await screen.findByRole('button', { name: /^Скасувати: №/, hidden: true }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0].url).toMatch(/\/track-edits\/e1\/undo$/)
  })
})
