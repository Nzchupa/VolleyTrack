import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { ExportPanel } from './ExportPanel'
import { formatClock } from '@/lib/format'

import { buildExportRequest } from './exportRequest'

const base = {
  overlay: 'both' as const,
  labels: true,
  minimap: false,
  resolution: '720' as const,
  rallyId: 'r1',
  fromS: 10,
  toS: 40,
}

describe('buildExportRequest', () => {
  it('sends only the chosen range', () => {
    expect(buildExportRequest({ ...base, range: 'all' })).toEqual({
      overlay: 'both',
      labels: true,
      minimap: false,
      resolution: '720',
    })
    expect(buildExportRequest({ ...base, range: 'rally' }).rally_id).toBe('r1')
    const custom = buildExportRequest({ ...base, range: 'custom' })
    expect([custom.from_s, custom.to_s, custom.rally_id]).toEqual([10, 40, undefined])
  })

  it('asks for people off the court only when chosen', () => {
    expect(buildExportRequest({ ...base, range: 'all', allPeople: true }).all_people).toBe(true)
    expect(buildExportRequest({ ...base, range: 'all' })).not.toHaveProperty('all_people')
    expect(buildExportRequest({ ...base, range: 'all', ball: false }).ball).toBe(false)
  })

  it('formats m:ss', () => {
    expect(formatClock(75.9)).toBe('1:15')
    expect(formatClock(-3)).toBe('0:00')
  })
})

describe('ExportPanel', () => {
  it('lists a finished export with a download link and opens the options dialog', async () => {
    vi.mocked(fetch).mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => [
        {
          id: 'e1',
          video_id: 'v1',
          status: 'done',
          progress: 1,
          stage: null,
          error: null,
          created_at: '2026-12-15T16:00:00Z',
          overlay: 'skeletons',
          labels: true,
          minimap: true,
          resolution: 'source',
          rally_id: null,
          from_s: 0,
          to_s: 65,
          size_bytes: 3 * 1024 * 1024,
        },
      ],
    } as unknown as Response)

    render(
      <Providers>
        <ExportPanel videoId="v1" fps={25} currentTime={12} durationS={600} />
      </Providers>,
    )

    const link = await screen.findByRole('link', { name: /Завантажити/ })
    expect(link).toHaveAttribute('href', '/api/exports/e1/download')
    expect(screen.getByText(/Скелети · 0:00–1:05/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Зберегти відео \(MP4\)/ }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Зберегти відео' })).toBeEnabled()
  })
})
