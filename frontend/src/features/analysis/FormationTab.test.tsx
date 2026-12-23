import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { scoreApi, teamsApi, type EventScore, type Team } from '@/lib/api'

import { FormationTab } from './FormationTab'

it('shows the rallies of all videos and can keep only one serving team', async () => {
  const rally = (id: string, video_id: string, serving_team_id: string) => ({
    id,
    video_id,
    fps: 25,
    frame_start: 250,
    frame_end: 500,
    set_no: 1,
    serving_team_id,
  })
  vi.spyOn(teamsApi, 'list').mockResolvedValue([
    { id: 'a', name: 'Наші' },
    { id: 'b', name: 'Гості' },
  ] as Team[])
  vi.spyOn(scoreApi, 'event').mockResolvedValue({
    team_a_id: 'a',
    team_b_id: 'b',
    rallies: [rally('r1', 'v1', 'a'), rally('r2', 'v2', 'b')],
  } as unknown as EventScore)
  const watch = vi.fn()
  render(
    <Providers>
      <MemoryRouter>
        <FormationTab eventId="e" onOpenVideos={() => {}} onWatch={watch} />
      </MemoryRouter>
    </Providers>,
  )
  const list = await screen.findByLabelText('Розіграш')
  await waitFor(() => expect(list).toHaveTextContent('№2 · сет 1 · 0:10 · подає Гості'))

  fireEvent.change(screen.getByLabelText('Подає'), { target: { value: 'b' } })
  expect(list).not.toHaveTextContent('№1')
  fireEvent.click(screen.getByRole('button', { name: 'Дивитися' }))
  expect(watch).toHaveBeenCalledWith('v2', 10)
})
