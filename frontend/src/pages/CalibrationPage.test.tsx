import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import CalibrationPage from './CalibrationPage'

function json(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as unknown as Response
}

const PREVIEW = {
  homography: [
    [0.01, 0, 0],
    [0, 0.01, 0],
    [0, 0, 1],
  ],
  lens: null,
  reprojection_error_px: 0,
  error_cm: null,
  point_errors: {},
  visible_polygon: [],
  lines: [],
}

describe('CalibrationPage', () => {
  afterEach(cleanup)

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
          lens: null,
          error_cm: null,
          point_errors: {},
          visible_polygon: [],
          near_side_team_id: 't2',
        })
      }
      if (url.endsWith('/calibration/preview')) {
        return json(PREVIEW)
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
    expect(await screen.findByText(/З 4 точками перевірити точність неможливо/)).toBeInTheDocument()
    const select = (await screen.findByDisplayValue('Наші')) as HTMLSelectElement
    expect(select.value).toBe('t2')

    // A point can be taken away again, and the page says that this is not saved yet.
    expect(screen.queryByText('Є незбережені зміни')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Прибрати точку: Кут зліва знизу' }))
    expect(screen.getByText('Розставлено точок: 3')).toBeInTheDocument()
    expect(screen.getByText('Є незбережені зміни')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Назад' }))
    expect(await screen.findByRole('dialog', { name: 'Підтвердіть дію' })).toHaveTextContent(
      'Вийти без збереження?',
    )
  })

  it('shows the players clicked at the start with team, zone and saves them', async () => {
    // Homography: 100 px = 1 m, so the click at (750, 300) is x 7.5 m, y 3 m = zone 1, near.
    const calls: { url: string; body?: string; method?: string }[] = []
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      const url = String(input)
      calls.push({ url, body: init?.body as string | undefined, method: init?.method })
      if (url.endsWith('/videos/v1/calibration')) {
        return json({
          video_id: 'v1',
          frame_idx: 0,
          points: {},
          homography: [
            [0.01, 0, 0],
            [0, 0.01, 0],
            [0, 0, 1],
          ],
          reprojection_error_px: 0,
          lens: null,
          error_cm: null,
          point_errors: {},
          visible_polygon: [],
          near_side_team_id: 't2',
        })
      }
      if (url.endsWith('/videos/v1/anchors') || url.endsWith('/videos/v1/anchors/0')) {
        return json([
          {
            id: 'a1',
            frame_idx: 0,
            x_px: 750,
            y_px: 300,
            x_m: 7.5,
            y_m: 3,
            side: 'near',
            team_id: null,
            number: 7,
            libero: false,
            zone: 1,
          },
        ])
      }
      if (url.endsWith('/events/e1')) {
        return json({ id: 'e1', team_a_id: 't1', team_b_id: 't2' })
      }
      if (url.endsWith('/calibration/preview')) {
        return json(PREVIEW)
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

    fireEvent.click(await screen.findByRole('tab', { name: 'Гравці на старті' }))
    expect(await screen.findByDisplayValue('7')).toBeInTheDocument()
    expect(await screen.findByText('Зона 1')).toBeInTheDocument()
    expect(await screen.findByText('Авто: Наші')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Зберегти гравців' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true))
    const put = calls.find((c) => c.method === 'PUT')!
    expect(put.url).toMatch(/\/videos\/v1\/anchors\/0$/)
    expect(JSON.parse(put.body!)).toEqual({
      anchors: [{ x_px: 750, y_px: 300, team_id: null, number: 7, libero: false }],
    })
  })

  it('keeps unsaved players when the frame changes and shows a copied calibration', async () => {
    const calibration = (points: Record<string, number[]>) => ({
      video_id: 'v1',
      frame_idx: 0,
      points,
      homography: [
        [0.01, 0, 0],
        [0, 0.01, 0],
        [0, 0, 1],
      ],
      reprojection_error_px: 0,
      lens: null,
      error_cm: null,
      point_errors: {},
      visible_polygon: [],
      near_side_team_id: null,
    })
    const player = { id: 'a1', frame_idx: 0, x_px: 750, y_px: 300, side: 'near', team_id: null }
    vi.mocked(fetch).mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/calibration/copy-from/v2')) {
        return json(calibration({ corner_bl: [1, 1], corner_br: [2, 1], net_l: [1, 2] }))
      }
      if (url.endsWith('/videos/v1/calibration')) {
        return json(calibration({ corner_bl: [10, 600] }))
      }
      if (url.endsWith('/videos/v1/anchors')) {
        return json([{ ...player, number: 7, libero: false, zone: 1 }])
      }
      if (url.endsWith('/events/e1/videos')) {
        return json([{ id: 'v2', original_filename: 'second.mp4' }])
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

    expect(await screen.findByText('Розставлено точок: 1')).toBeInTheDocument()
    const source = (await screen.findByRole('option', { name: 'second.mp4' })).parentElement!
    fireEvent.change(source, { target: { value: 'v2' } })
    expect(await screen.findByText('Розставлено точок: 3')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('tab', { name: 'Гравці на старті' }))
    fireEvent.change(await screen.findByDisplayValue('7'), { target: { value: '12' } })
    const slider = screen.getByRole('slider')
    fireEvent.change(slider, { target: { value: '5' } })
    expect(screen.queryByDisplayValue('12')).not.toBeInTheDocument()
    fireEvent.change(slider, { target: { value: '0' } })
    expect(screen.getByDisplayValue('12')).toBeInTheDocument()
  })

  let newVideos = 0
  function openNewVideo(suggest: () => Promise<Response>) {
    // Its own video each time: the pages of one file share the query cache.
    const id = `new-${(newVideos += 1)}`
    const calls: { url: string; method?: string; body?: string }[] = []
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      const url = String(input)
      calls.push({ url, method: init?.method, body: init?.body as string | undefined })
      if (url.endsWith('/calibration/suggest')) return suggest()
      if (url.endsWith('/calibration/preview')) return json(PREVIEW)
      if (url.endsWith(`/videos/${id}/calibration`)) {
        return init?.method === 'PUT'
          ? json({ ...PREVIEW, ...JSON.parse(String(init.body)), video_id: id })
          : new Response('{}', { status: 404 })
      }
      if (url.endsWith(`/videos/${id}`)) {
        return json({ id, width: 1920, height: 1080, fps: 30, duration_s: 10 })
      }
      return json([])
    })
    render(
      <Providers>
        <MemoryRouter initialEntries={[`/events/e1/videos/${id}/calibrate`]}>
          <Routes>
            <Route path="/events/:eventId/videos/:videoId/calibrate" element={<CalibrationPage />} />
          </Routes>
        </MemoryRouter>
      </Providers>,
    )
    return calls
  }

  const FOUND = {
    corner_bl: [100, 900],
    corner_br: [1800, 900],
    attack_bl: [400, 700],
    attack_br: [1500, 700],
  }

  it('asks for one point after the other while the program still searches', async () => {
    openNewVideo(() => new Promise(() => {}))
    expect(await screen.findByText(/Програма шукає майданчик/)).toBeVisible()
    expect(await screen.findByText(/Знайдіть на кадрі: Кут зліва зверху/)).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: 'Її не видно, далі' }))
    expect(screen.getByText(/Знайдіть на кадрі: Кут справа зверху/)).toBeVisible()
  })

  it('suggests players and numbers, and counts only what the owner confirms', async () => {
    const calls: { url: string; body?: string; method?: string }[] = []
    let asked = false
    // The third stands with the feet just over the line, but wears the near team's kit.
    const player = { y_px: 300, side: 'near' }
    vi.mocked(fetch).mockImplementation(async (input, init) => {
      const url = String(input)
      calls.push({ url, body: init?.body as string | undefined, method: init?.method })
      if (url.endsWith('/anchors/0/suggestions')) {
        asked ||= init?.method === 'POST'
        return json({
          status: asked ? 'ready' : 'none',
          progress: 0,
          stage: null,
          error: null,
          players: asked
            ? [
                { ...player, x_px: 750, number: 7, sure: true },
                { ...player, x_px: 450, number: 11, sure: false },
                { ...player, x_px: 150, y_px: 920, number: null, sure: false },
              ]
            : [],
          known_numbers: { t2: [7, 5, 10] },
        })
      }
      if (url.endsWith('/videos/v1/calibration')) {
        return json({
          video_id: 'v1',
          frame_idx: 0,
          points: {},
          homography: PREVIEW.homography,
          reprojection_error_px: 0,
          lens: null,
          error_cm: null,
          point_errors: {},
          visible_polygon: [],
          near_side_team_id: 't2',
        })
      }
      if (url.endsWith('/events/e1')) {
        return json({ id: 'e1', team_a_id: 't1', team_b_id: 't2' })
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

    fireEvent.click(await screen.findByRole('tab', { name: 'Гравці на старті' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Знайти гравців і номери' }))
    expect(await screen.findByText('Це №7?')).toBeInTheDocument()
    expect(screen.getByText('Позначено гравців: 0')).toBeInTheDocument()

    // Only the sure number is taken at once; the other two are asked one by one.
    fireEvent.click(screen.getByRole('button', { name: 'Підтвердити прочитані: 1' }))
    expect(screen.getByDisplayValue('7')).toBeInTheDocument()
    expect(screen.queryByText('Це №7?')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Так' }))
    expect(screen.queryByRole('button', { name: 'Обрати №7' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Обрати №5' }))
    expect(screen.getByText(/Усіх знайдених гравців переглянуто/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Зберегти гравців' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true))
    const body = JSON.parse(calls.find((c) => c.method === 'PUT')!.body!)
    expect(body.anchors.map((a: { number: number }) => a.number)).toEqual([7, 11, 5])
    expect(body.anchors.map((a: { team_id: string }) => a.team_id)).toEqual([null, null, 't2'])
  })

  it('offers the court it found and saves it with one click', async () => {
    const calls = openNewVideo(async () => json({ found: true, points: FOUND }))
    expect(await screen.findByText(/Програма знайшла майданчик/)).toBeVisible()
    expect(screen.getByText('Розставлено точок: 4')).toBeVisible()
    expect(screen.getByText(/деякі точки стоять приблизно/)).toBeVisible()
    expect(calls.some((call) => call.method === 'PUT')).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Так, зберегти' }))
    expect(await screen.findByText('Поле розмічено.')).toBeVisible()
    const put = calls.find((call) => call.method === 'PUT')
    expect(JSON.parse(put!.body!).points).toEqual(FOUND)
    expect(screen.queryByText(/Програма знайшла майданчик/)).toBeNull()
  })

  it('drops a wrong court and starts by hand', async () => {
    openNewVideo(async () => json({ found: true, points: FOUND }))
    fireEvent.click(await screen.findByRole('button', { name: 'Ні, поставлю точки самостійно' }))
    expect(screen.getByText('Розставлено точок: 0')).toBeVisible()
    expect(screen.getByText(/Знайдіть на кадрі: Кут зліва зверху/)).toBeVisible()
  })

  it('asks for the near corners when it finds nothing', async () => {
    openNewVideo(async () => json({ found: false, points: {} }))
    expect(await screen.findByText(/не змогла впевнено знайти/)).toBeVisible()
    expect(await screen.findByText(/Знайдіть на кадрі: Кут зліва знизу/)).toBeVisible()
    expect(screen.getByRole('button', { name: 'Знайти майданчик автоматично' })).toBeVisible()
  })
})
