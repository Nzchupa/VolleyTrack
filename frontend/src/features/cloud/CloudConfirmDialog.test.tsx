import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { CloudConfirmDialog } from './CloudConfirmDialog'

function mockEstimate(ready: boolean) {
  vi.mocked(fetch).mockResolvedValueOnce({
    ok: true,
    status: 200,
    json: async () => ({
      status: {
        installed: true,
        configured: ready,
        ready,
        problem: ready ? null : 'token_missing',
        gpu: 'L4',
      },
      estimate: {
        gpu: 'L4',
        frames: 3600,
        passes: ['person', 'ball'],
        fps: { person: 12, ball: 20 },
        measured: false,
        gpu_minutes: 11,
        upload_minutes: 1.7,
        total_minutes: 12.7,
        cost_usd: 0.15,
      },
    }),
  } as Response)
}

describe('CloudConfirmDialog', () => {
  afterEach(cleanup)

  it('shows time and cost and starts only on confirm', async () => {
    mockEstimate(true)
    const onConfirm = vi.fn()
    render(
      <Providers>
        <CloudConfirmDialog videoId="v1" onClose={() => {}} onConfirm={onConfirm} />
      </Providers>,
    )
    expect(await screen.findByText('L4')).toBeInTheDocument()
    expect(screen.getByText(/0,15/)).toBeInTheDocument()
    expect(onConfirm).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Обробити в хмарі' }))
    expect(onConfirm).toHaveBeenCalledWith('v1')
  })

  it('explains a missing token and blocks the start', async () => {
    mockEstimate(false)
    render(
      <Providers>
        <CloudConfirmDialog videoId="v1" onClose={() => {}} onConfirm={() => {}} />
      </Providers>,
    )
    expect(await screen.findByText(/modal setup/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Обробити в хмарі' })).toBeDisabled()
  })
})
