import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import EventPage from './EventPage'

const json = (body: unknown) =>
  ({ ok: true, status: 200, json: async () => body }) as unknown as Response

describe('EventPage', () => {
  it('opens a rally in its video at its start and keeps that in the address', async () => {
    const video = { id: 'v2', event_id: 'e1', status: 'processed', order_index: 0, original_filename: 'set2.mp4', fps: 25, duration_s: 60 }
    const rally = { id: 'r1', video_id: 'v2', video: 'set2.mp4', fps: 25, frame_start: 250, frame_end: 500, point_team_id: null, serving_team_id: null }
    vi.mocked(fetch).mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/events/e1')) return json({ id: 'e1', kind: 'match', title: 'Фінал' })
      if (url.endsWith('/events/e1/videos')) return json([video])
      if (url.endsWith('/videos/v2')) return json(video)
      if (url.endsWith('/events/e1/score')) {
        return json({ event_id: 'e1', needs_teams: true, rallies: [rally], sets: [], sets_won: [0, 0] })
      }
      if (url.endsWith('/events/e1/review')) return json({ rallies: 1, reviewed: 0, doubtful: [] })
      if (url.endsWith('/events/e1/score-check')) return json({ needs_teams: true, rallies: 1, real: [], sets: [] })
      if (url.endsWith('/events/e1/stats')) return json({ players: {} })
      if (/\/(overlay|positions)/.test(url)) return json({ fps: 25, frames: [], tracks: {} })
      return json([])
    })
    const router = createMemoryRouter([{ path: '/events/:eventId', element: <EventPage /> }], {
      initialEntries: ['/events/e1?tab=rallies'],
    })
    const { container } = render(
      <Providers>
        <RouterProvider router={router} />
      </Providers>,
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Дивитися' }))
    await waitFor(() => expect(container.querySelector('video')?.currentTime).toBe(10))
    expect(router.state.location.search).toBe('?tab=videos&video=v2&t=10.0')
  })
})
