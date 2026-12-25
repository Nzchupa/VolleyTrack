import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import App from '@/app/App'
import { Providers } from '@/app/providers'

describe('App shell', () => {
  it('renders Ukrainian navigation and the default page', async () => {
    render(
      <Providers>
        <MemoryRouter>
          <App />
        </MemoryRouter>
      </Providers>,
    )

    expect((await screen.findAllByText('Події')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('Команди').length).toBeGreaterThan(0)
    expect(screen.getAllByText('VolleyTrack').length).toBeGreaterThan(0)
  })
})
