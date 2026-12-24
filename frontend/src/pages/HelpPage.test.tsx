import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import HelpPage from '@/pages/HelpPage'

afterEach(() => vi.unstubAllGlobals())

describe('HelpPage', () => {
  it('shows the guide and opens the demo match', async () => {
    const calls: string[] = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        calls.push(`${init?.method ?? 'GET'} ${url}`)
        return new Response(JSON.stringify({ id: 'demo-1', title: 'Демо-матч' }), { status: 201 })
      }),
    )
    render(
      <Providers>
        <MemoryRouter initialEntries={['/help']}>
          <Routes>
            <Route path="/help" element={<HelpPage />} />
            <Route path="/events/demo-1" element={<p>demo event</p>} />
          </Routes>
        </MemoryRouter>
      </Providers>,
    )
    expect(screen.getByRole('heading', { name: 'Перший матч крок за кроком' })).toBeTruthy()
    expect(screen.getAllByRole('listitem').length).toBeGreaterThan(20)
    fireEvent.click(screen.getByRole('button', { name: 'Відкрити демо-матч' }))
    await waitFor(() => expect(screen.getByText('demo event')).toBeTruthy())
    expect(calls).toContain('POST /api/demo')
  })
})
