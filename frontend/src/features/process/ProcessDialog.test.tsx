import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { processingApi, type Event, type Preflight, type PreflightVideo, type Team } from '@/lib/api'

import { ProcessDialog } from './ProcessDialog'

const GB = 1024 ** 3
const event = { id: 'e1', kind: 'match', title: 'Фінал', team_a_id: 'a', team_b_id: 'b' } as Event
const teams = [
  { id: 'a', name: 'Ми' },
  { id: 'b', name: 'Вони' },
] as Team[]

const file = (id: string, changes: Partial<PreflightVideo> = {}): PreflightVideo => ({
  video_id: id,
  name: `${id}.mp4`,
  processed: false,
  reason: null,
  calibration: null,
  warnings: [],
  needed_bytes: 0.1 * GB,
  ...changes,
})
const copied = { video_id: 'one', video_name: 'one.mp4', frame_idx: 5, near_side_team_id: 'a' }

function open(videos: PreflightVideo[], changes: Partial<Preflight> = {}, videoId?: string) {
  vi.spyOn(processingApi, 'check').mockResolvedValue({
    disk: { free_bytes: 50 * GB, reserve_bytes: GB, drive: null },
    teams_missing: false,
    videos,
    ...changes,
  })
  const onClose = vi.fn()
  render(
    <MemoryRouter>
      <Providers>
        <ProcessDialog
          event={event}
          teams={teams}
          videos={[]}
          videoId={videoId}
          preset="eco"
          onClose={onClose}
        />
      </Providers>
    </MemoryRouter>,
  )
  return onClose
}

describe('ProcessDialog', () => {
  const start = vi.spyOn(processingApi, 'start')
  beforeEach(() => {
    start.mockReset().mockResolvedValue({ queued: 1 })
  })
  afterEach(async () => {
    cleanup()
    // The answer of a closed dialog is forgotten right after it (DE: danach vergessen).
    await new Promise((resolve) => setTimeout(resolve, 5))
  })

  it('starts by itself when nothing is wrong, without files that have results', async () => {
    const onClose = open([file('one', { processed: true }), file('two'), file('three')])
    await waitFor(() => expect(onClose).toHaveBeenCalled())
    expect(start).toHaveBeenCalledTimes(1)
    expect(start).toHaveBeenCalledWith('e1', 'eco', [
      { video_id: 'two', calibration: null },
      { video_id: 'three', calibration: null },
    ])
  })

  it('shows a calibration taken over and lets the near team be changed', async () => {
    open([file('one'), file('two', { calibration: copied })])
    fireEvent.change(await screen.findByLabelText('Яка команда ближче до камери?'), {
      target: { value: 'b' },
    })
    expect(start).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Обробити (2)' }))
    await waitFor(() => expect(start).toHaveBeenCalled())
    expect(start.mock.calls[0][2][1].calibration).toEqual({
      video_id: 'one',
      frame_idx: 5,
      near_side_team_id: 'b',
    })
  })

  it('names the problems and leaves out what cannot start', async () => {
    open(
      [
        file('one', { warnings: [{ code: 'camera_moved', share: 0.4, at_s: 1945 }] }),
        file('two', { reason: 'other_view' }),
      ],
      { disk: { free_bytes: 0.5 * GB, reserve_bytes: GB, drive: 'C:' } },
    )
    expect(await screen.findByText(/приблизно 40 % відео .* уперше близько 32:25/)).toBeDefined()
    expect(screen.getByText(/На диску C: вільно лише/)).toBeDefined()
    expect(screen.getByRole('checkbox', { name: 'two.mp4' })).toHaveProperty('disabled', true)
    expect(screen.getByRole('link', { name: 'Розмітити поле' }).getAttribute('href')).toBe(
      '/events/e1/videos/two/calibrate',
    )
    expect(start).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Обробити (1)' }))
    await waitFor(() =>
      expect(start).toHaveBeenCalledWith('e1', 'eco', [{ video_id: 'one', calibration: null }]),
    )
  })

  it('keeps the dialog with the reason when the start is refused', async () => {
    start.mockRejectedValue(new Error('Це відео вже обробляється.'))
    const onClose = open([file('one', { processed: true })], {}, 'one')
    expect(await screen.findByRole('alert')).toHaveProperty(
      'textContent',
      'Це відео вже обробляється.',
    )
    expect(onClose).not.toHaveBeenCalled()
  })
})
