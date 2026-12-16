import { render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import CalibrationPage from './CalibrationPage'

function json(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as unknown as Response
}

describe('CalibrationPage', () => {
  it('loads the saved points and near-side team instead of starting empty', async () => {
    vi.mocked(fetch).mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/videos/v1/calibration')) {
        return json({
          video_id: 'v1',
          frame_idx: 0,
          points: {
            corner_bl: [10, 600],
            corner_br: [900, 620],
            attack_bl: [200, 400],
            attack_br: [800, 410],
          },
          homography: [
            [1, 0, 0],
            [0, 1, 0],
            [0, 0, 1],
          ],
          reprojection_error_px: 0,
          visible_polygon: [],
          near_side_team_id: 't2',
        })
      }
      if (url.endsWith('/teams')) {
        return json([
          { id: 't1', name: 'Гості', color_primary: '#000000', color_libero: null, is_mine: false },
          { id: 't2', name: 'Наші', color_primary: '#ffffff', color_libero: null, is_mine: true },
        ])
      }
      if (url.endsWith('/videos/v1')) {
        return json({ id: 'v1', width: 1920, height: 1080, fps: 30, duration_s: 10 })
      }
      return json([])
    })

    render(
      <Providers>
        <MemoryRouter initialEntries={['/events/e1/videos/v1/calibrate']}>
          <Routes>
            <Route path="/events/:eventId/videos/:videoId/calibrate" element={<CalibrationPage />} />
          </Routes>
        </MemoryRouter>
      </Providers>,
    )

    expect(await screen.findByText('Розставлено точок: 4')).toBeInTheDocument()
    expect(await screen.findByText(/З 4 точками похибка завжди 0/)).toBeInTheDocument()
    const select = (await screen.findByDisplayValue('Наші')) as HTMLSelectElement
    expect(select.value).toBe('t2')
  })
})
