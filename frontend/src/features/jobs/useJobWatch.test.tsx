import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'

import { jobsApi, type Job } from '@/lib/api'

import { useJobWatch } from './useJobWatch'

afterEach(() => vi.restoreAllMocks())

it('loads derived data again when the last job ends, on any page', async () => {
  const job = { id: 'j', kind: 'stats', status: 'running', progress: 0.5, video_id: 'v' } as Job
  const list = vi.spyOn(jobsApi, 'list').mockResolvedValue([job])
  const client = new QueryClient()
  const stale = (key: string) => client.getQueryState([key, 'e'])?.isInvalidated
  for (const key of ['score-check', 'event-defence', 'teams']) {
    client.setQueryData([key, 'e'], {})
  }
  const { result } = renderHook(() => useJobWatch(), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>
        <MemoryRouter>{children}</MemoryRouter>
      </QueryClientProvider>
    ),
  })
  await waitFor(() => expect(result.current).not.toBeNull())
  expect(stale('score-check')).toBe(false)

  list.mockResolvedValue([{ ...job, status: 'done' }])
  await act(() => client.invalidateQueries({ queryKey: ['jobs'] }))
  await waitFor(() => expect(stale('score-check')).toBe(true))
  expect(stale('event-defence')).toBe(true)
  expect(stale('teams')).toBe(false)
})
