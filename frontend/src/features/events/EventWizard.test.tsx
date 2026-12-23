import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { eventsApi, teamsApi, videosApi, type Event, type Team, type Video } from '@/lib/api'

import { EventWizard } from './EventWizard'

it('makes the event with a new team and uploads its videos in order', async () => {
  vi.spyOn(teamsApi, 'list').mockResolvedValue([{ id: 't1', name: 'Наші' } as Team])
  vi.spyOn(teamsApi, 'create').mockResolvedValue({ id: 't2', name: 'Гості' } as Team)
  const create = vi.spyOn(eventsApi, 'create').mockResolvedValue({ id: 'e9' } as Event)
  const upload = vi.spyOn(videosApi, 'upload').mockResolvedValue({ id: 'v' } as Video)
  const router = createMemoryRouter([
    { path: '/', element: <EventWizard open onClose={() => {}} /> },
    { path: '/events/:id', element: <p>event page</p> },
  ])
  const { container } = render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  )
  fireEvent.change(screen.getByLabelText('Назва'), { target: { value: 'Фінал' } })
  fireEvent.click(screen.getByRole('button', { name: 'Далі' }))

  await screen.findAllByRole('option', { name: 'Наші' })
  fireEvent.change(screen.getByLabelText('Команда A'), { target: { value: 't1' } })
  fireEvent.change(screen.getByLabelText(/Додайте команду/), { target: { value: 'Гості' } })
  fireEvent.click(screen.getByRole('button', { name: 'Додати' }))
  await waitFor(() => expect(screen.getByLabelText('Команда B')).toHaveValue('t2'))
  fireEvent.click(screen.getByRole('button', { name: 'Далі' }))

  const files = ['set10.mp4', 'set2.mp4'].map((name) => new File(['x'], name))
  fireEvent.change(container.querySelector('input[type=file]')!, { target: { files } })
  fireEvent.click(screen.getByRole('button', { name: 'Створити подію' }))

  expect(await screen.findByText('event page')).toBeVisible()
  expect(router.state.location.pathname).toBe('/events/e9')
  expect(create).toHaveBeenCalledWith(
    expect.objectContaining({ title: 'Фінал', team_a_id: 't1', team_b_id: 't2' }),
  )
  await waitFor(() => expect(upload).toHaveBeenCalledTimes(2))
  expect(upload.mock.calls.map(([, file]) => file.name)).toEqual(['set2.mp4', 'set10.mp4'])
})
