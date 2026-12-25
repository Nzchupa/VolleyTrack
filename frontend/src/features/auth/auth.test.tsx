import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from '@/app/App'
import { Providers } from '@/app/providers'

const SECRET = 'мій-пароль'
let password: string | null = null
let signedIn = true
let sent: { call: string; body: Record<string, unknown> }[] = []

/** The API as far as the password goes; every list is empty. */
function answer(call: string, body: Record<string, unknown>): [number, unknown] {
  const status = () => ({ password_set: password !== null, signed_in: password === null || signedIn })
  switch (call) {
    case 'GET /api/auth/status':
      return [200, status()]
    case 'POST /api/auth/login':
      if (body.password !== password) return [403, { detail: 'wrong password' }]
      signedIn = true
      return [200, status()]
    case 'POST /api/auth/logout':
      signedIn = false
      return [204, null]
    case 'PUT /api/auth/password':
      if (password !== null && body.current !== password) return [403, { detail: 'wrong password' }]
      password = body.new as string | null
      return [200, status()]
    case 'GET /api/settings':
      return status().signed_in ? [200, {}] : [401, { detail: 'password required' }]
    case 'GET /api/settings/storage':
      return [200, { total_bytes: 0, events: [] }]
    default:
      return status().signed_in ? [200, []] : [401, { detail: 'password required' }]
  }
}

const show = (path = '/') =>
  render(
    <Providers>
      <MemoryRouter initialEntries={[path]}>
        <App />
      </MemoryRouter>
    </Providers>,
  )

const type = (label: string, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
const press = (name: string, where = screen.getByRole('dialog')) =>
  fireEvent.click(within(where).getByRole('button', { name }))

describe('password of the app', () => {
  beforeEach(() => {
    password = null
    signedIn = true
    sent = []
    vi.mocked(fetch).mockImplementation(async (url, options) => {
      const call = `${options?.method ?? 'GET'} ${String(url)}`
      const body = options?.body ? JSON.parse(String(options.body)) : {}
      sent.push({ call, body })
      const [status, result] = answer(call, body)
      return {
        ok: status < 400,
        status,
        json: async () => result,
        text: async () => JSON.stringify(result),
      } as unknown as Response
    })
  })

  it('locks, refuses a wrong password and opens the same page again', async () => {
    password = SECRET
    show('/settings')
    expect(await screen.findByText('Пароль увімкнено.')).toBeInTheDocument()
    fireEvent.click(screen.getAllByRole('button', { name: 'Заблокувати' })[0]!)

    expect(await screen.findByLabelText('Пароль')).toHaveFocus()
    expect(screen.queryByRole('navigation')).not.toBeInTheDocument()
    type('Пароль', 'не той')
    fireEvent.click(screen.getByRole('button', { name: 'Увійти' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Неправильний пароль.')

    type('Пароль', SECRET)
    fireEvent.click(screen.getByLabelText("Запам'ятати на цьому комп'ютері"))
    fireEvent.click(screen.getByRole('button', { name: 'Увійти' }))
    expect(await screen.findByRole('heading', { name: 'Налаштування' })).toBeInTheDocument()
    expect(sent.filter((s) => s.call.endsWith('/login')).at(-1)?.body.remember).toBe(true)
  })

  it('asks for the password when the API says that the session is over', async () => {
    password = SECRET
    show('/settings')
    await screen.findByText('Пароль увімкнено.')
    signedIn = false
    fireEvent.click(screen.getAllByText('Команди')[0]!)
    expect(await screen.findByRole('button', { name: 'Увійти' })).toBeInTheDocument()
  })

  it('is switched on, changed and switched off in the settings', async () => {
    show('/settings')
    fireEvent.click(await screen.findByRole('button', { name: 'Увімкнути пароль' }))
    expect(screen.queryByRole('button', { name: 'Заблокувати' })).not.toBeInTheDocument()
    type('Новий пароль', 'abc')
    press('Увімкнути пароль')
    expect(screen.getByRole('alert')).toHaveTextContent('закороткий')
    type('Новий пароль', SECRET)
    type('Новий пароль ще раз', `${SECRET}!`)
    press('Увімкнути пароль')
    expect(screen.getByRole('alert')).toHaveTextContent('не збігаються')
    expect(password).toBeNull()
    type('Новий пароль ще раз', SECRET)
    press('Увімкнути пароль')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(password).toBe(SECRET)

    fireEvent.click(await screen.findByRole('button', { name: 'Змінити пароль' }))
    type('Теперішній пароль', 'не той')
    type('Новий пароль', 'другий-пароль')
    type('Новий пароль ще раз', 'другий-пароль')
    press('Змінити пароль')
    expect(await screen.findByRole('alert')).toHaveTextContent('Неправильний пароль.')
    type('Теперішній пароль', SECRET)
    press('Змінити пароль')
    await waitFor(() => expect(password).toBe('другий-пароль'))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Вимкнути пароль' }))
    type('Теперішній пароль', 'другий-пароль')
    press('Вимкнути пароль')
    expect(await screen.findByRole('button', { name: 'Увімкнути пароль' })).toBeInTheDocument()
    expect(password).toBeNull()
  })

  it('still shows the app when the API cannot be reached', async () => {
    vi.mocked(fetch).mockRejectedValue(new TypeError('Failed to fetch'))
    await act(async () => void show())
    expect((await screen.findAllByRole('alert'))[0]).toHaveTextContent(/Немає зв'язку/)
  })
})
