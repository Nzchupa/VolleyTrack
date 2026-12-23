import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { Providers } from '@/app/providers'
import TeamsPage from './TeamsPage'

describe('TeamsPage', () => {
  it('renders the empty state when there are no teams', async () => {
    render(
      <Providers>
        <MemoryRouter>
          <TeamsPage />
        </MemoryRouter>
      </Providers>,
    )

    expect(await screen.findByText(/Ще немає команд/)).toBeInTheDocument()
  })
})
