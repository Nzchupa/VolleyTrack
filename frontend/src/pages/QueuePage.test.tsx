import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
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

  it('removes a finished job but not an active one', async () => {
    const jobs = [
      { id: 'done1', video_id: 'v1', kind: 'detect', preset: null, status: 'done', progress: 1, stage: null, error: null },
      { id: 'run1', video_id: 'v1', kind: 'track', preset: null, status: 'running', progress: 0.2, stage: null, error: null },
    ]
    const fetchMock = vi.mocked(fetch)
    // The query cache is shared between tests, so answer every jobs request the same way.
    fetchMock.mockImplementation(async (_input, init) =>
      ({
        ok: true,
        status: init?.method === 'DELETE' ? 204 : 200,
        json: async () => jobs,
      }) as unknown as Response,
    )

    // Earlier tests' renders stay in the document; query only this one.
    const { container } = render(
      <Providers>
        <MemoryRouter>
          <QueuePage />
        </MemoryRouter>
      </Providers>,
    )

    await waitFor(() => expect(within(container).getAllByRole('button', { name: 'Прибрати з черги' })).toHaveLength(2))
    const [removeDone, removeRunning] = within(container).getAllByRole('button', { name: 'Прибрати з черги' })
    expect(removeRunning).toBeDisabled() // a running job must be cancelled first
    fireEvent.click(removeDone)
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith('/api/jobs/done1', expect.objectContaining({ method: 'DELETE' })),
    )
    fetchMock.mockImplementation(async () => ({ ok: true, status: 200, json: async () => [] }) as unknown as Response)
  })
})
