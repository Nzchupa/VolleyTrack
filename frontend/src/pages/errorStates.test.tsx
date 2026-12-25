import type { ReactNode } from 'react'

import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { FormationTab } from '@/features/analysis/FormationTab'
import { PlayersTab } from '@/features/analysis/PlayersTab'
import { RalliesTab } from '@/features/analysis/RalliesTab'
import EventsPage from './EventsPage'
import TeamsPage from './TeamsPage'

const show = (page: ReactNode) =>
  render(
    <Providers>
      <MemoryRouter>{page}</MemoryRouter>
    </Providers>,
  )

describe('a failed request is not shown as "no data"', () => {
  beforeEach(() => {
    vi.mocked(fetch).mockRejectedValue(new TypeError('Failed to fetch'))
  })

  it.each([
    ['players', <PlayersTab view="" onViewChange={() => {}} onOpenRallies={() => {}} playerKey={null} onPlayerChange={() => {}} part="" onPartChange={() => {}} eventId="e-players" onOpenVideos={() => {}} onWatch={() => {}} />, /Статистики ще немає/],
    ['formation', <FormationTab eventId="e-formation" onOpenVideos={() => {}} onWatch={() => {}} />, /Розіграш/],
    ['rallies', <RalliesTab part="" onPartChange={() => {}} onReview={vi.fn()} onCheckScore={vi.fn()} onShowPlayers={() => {}} eventId="e-rallies" onOpenVideos={() => {}} onWatch={() => {}} />, /Розіграш/],
    ['events', <EventsPage />, /Ще немає подій/],
  ])('%s', async (_name, page, emptyText) => {
    show(page)
    expect((await screen.findAllByRole('alert'))[0]).toHaveTextContent(/Немає зв'язку/)
    expect(screen.queryByText(emptyText)).not.toBeInTheDocument()
  })

  it('loads again on retry', async () => {
    show(<TeamsPage />)
    const button = await screen.findByRole('button', { name: 'Спробувати ще' })
    vi.mocked(fetch).mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => [],
    } as unknown as Response)
    fireEvent.click(button)
    expect(await screen.findByText(/Ще немає команд/)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })
})
