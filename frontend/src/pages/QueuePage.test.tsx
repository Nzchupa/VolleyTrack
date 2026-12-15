import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import QueuePage from './QueuePage'

describe('QueuePage', () => {
  it('renders the empty state when there are no jobs', async () => {
    render(
      <Providers>
        <MemoryRouter>
          <QueuePage />
        </MemoryRouter>
      </Providers>,
    )

    expect(await screen.findByText('Черга порожня')).toBeInTheDocument()
  })

  it('renders job.kind from a WS-shaped message', async () => {
    vi.mocked(fetch).mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => [
        {
          id: 'j1',
          video_id: 'v1',
          kind: 'detect',
          preset: null,
          status: 'running',
          progress: 0.5,
          stage: 'detecting',
          error: null,
        },
      ],
    } as unknown as Response)

    render(
      <Providers>
        <MemoryRouter>
          <QueuePage />
        </MemoryRouter>
      </Providers>,
    )

    expect(await screen.findByText('Детекція')).toBeInTheDocument()
    // Status badge is translated, not the raw API value.
    expect(screen.getAllByText('Виконується').length).toBeGreaterThan(0)
    expect(screen.queryByText('running')).not.toBeInTheDocument()
  })
})
