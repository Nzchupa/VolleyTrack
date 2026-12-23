import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { BackupsPanel } from './BackupsPanel'

const BACKUP = {
  id: 'b1',
  created_at: '2026-12-20T10:00:00+00:00',
  reason: 'manual',
  events: 3,
  videos: 5,
  teams: 2,
  size_bytes: 2048,
}

const calls: string[] = []
let restoreAnswer = { ok: true, status: 200, body: { saved_as: 'b2' } as unknown }

describe('BackupsPanel', () => {
  beforeEach(() => {
    calls.length = 0
    restoreAnswer = { ok: true, status: 200, body: { saved_as: 'b2' } }
    vi.mocked(fetch).mockImplementation(async (url, options) => {
      const call = `${options?.method ?? 'GET'} ${String(url)}`
      calls.push(call)
      const { ok, status, body } = call.endsWith('/restore')
        ? restoreAnswer
        : { ok: true, status: 200, body: call.startsWith('GET') ? [BACKUP] : BACKUP }
      return {
        ok,
        status,
        json: async () => body,
        text: async () => JSON.stringify(body),
      } as unknown as Response
    })
  })

  const show = () =>
    render(
      <Providers>
        <BackupsPanel />
      </Providers>,
    )

  async function openQuestion() {
    fireEvent.click(await screen.findByRole('button', { name: 'Відновити' }))
    return screen.findByRole('dialog')
  }

  it('lists what a backup holds and links to its file', async () => {
    show()
    expect(await screen.findByText(/Подій: 3 · Відео: 5 · Команд: 2/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Завантажити копію/ })).toHaveAttribute(
      'href',
      '/api/backups/b1/download',
    )
  })

  it('makes a backup with one button', async () => {
    show()
    fireEvent.click(await screen.findByRole('button', { name: 'Зробити копію' }))
    await waitFor(() => expect(calls).toContain('POST /api/backups'))
  })

  it('restores only after the owner agreed, then loads everything again', async () => {
    show()
    let dialog = await openQuestion()
    expect(dialog).toHaveTextContent(/збереже теперішній стан/)
    fireEvent.click(within(dialog).getByRole('button', { name: 'Скасувати' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(calls).not.toContain('POST /api/backups/b1/restore')

    dialog = await openQuestion()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Відновити' }))
    await waitFor(() => expect(calls).toContain('POST /api/backups/b1/restore'))
    await waitFor(() => expect(calls[calls.length - 1]).toBe('GET /api/backups'))
  })

  it('says in words why a restore is not possible now', async () => {
    restoreAnswer = { ok: false, status: 409, body: { detail: 'videos are being processed' } }
    show()
    const dialog = await openQuestion()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Відновити' }))
    expect(await screen.findByText(/Зараз обробляються відео/)).toBeInTheDocument()
  })
})
