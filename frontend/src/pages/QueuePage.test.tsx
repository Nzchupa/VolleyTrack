import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { Providers } from '@/app/providers'
import QueuePage from './QueuePage'

describe('QueuePage', () => {
  it('renders the empty state when there are no jobs', async () => {
    render(
      <Providers>
        <MemoryRouter>
          <QueuePage />
        </MemoryRouter>
      </Providers>,
    )

    expect(await screen.findByText('Черга порожня')).toBeInTheDocument()
  })
})
