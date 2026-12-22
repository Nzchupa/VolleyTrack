import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'

import { LineupPanel } from './LineupPanel'

function json(body: unknown): Response {
  return { ok: true, status: 200, json: async () => body } as unknown as Response
}

describe('LineupPanel', () => {
  afterEach(cleanup)

  it('keeps the start of an edited lineup and replaces it instead of adding a copy', async () => {
    const posts: unknown[] = []
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      const url = String(input)
      if (init?.method === 'POST') {
        posts.push(JSON.parse(init.body as string))
        return json({ applied: { slots: {}, missing_zones: [] } })
      }
      if (url.endsWith('/teams')) {
        return json([{ id: 'team', name: 'Наші', color_primary: '#ffffff', is_mine: true }])
      }
      if (url.endsWith('/lineups')) {
        return json([{ id: 'l1', team_id: 'team', from_frame: 2500, zones: { '1': 5 }, libero: null }])
      }
      return json([])
    })
    render(
      <Providers>
        <LineupPanel videoId="v1" fps={25} currentTime={10} />
      </Providers>,
    )

    fireEvent.click(await screen.findByRole('button', { name: /Наші · з 100 с/ }))
    fireEvent.change(screen.getByLabelText('Зона 1'), { target: { value: '8' } })
    fireEvent.click(screen.getByRole('button', { name: 'Зберегти й призначити' }))
    await waitFor(() => expect(posts).toHaveLength(1))
    expect(posts[0]).toMatchObject({ from_frame: 2500, replaces: 'l1', zones: { '1': 8 } })

    // Adding starts from an empty form.
    fireEvent.click(await screen.findByRole('button', { name: 'Додати' }))
    expect(screen.getByLabelText('Зона 1')).toHaveValue(null)
  })
})
