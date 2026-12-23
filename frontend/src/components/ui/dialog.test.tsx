import { useState } from 'react'

import { fireEvent, render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import '@/i18n'

import { Dialog } from './dialog'
import { Menu } from './menu'

function Page() {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button onClick={() => setOpen(true)}>open</button>
      <Dialog open={open} onClose={() => setOpen(false)} title="Назва">
        <input aria-label="first" />
        <button>last</button>
      </Dialog>
    </>
  )
}

it('keeps the focus inside, closes on Esc and gives the focus back', () => {
  render(<Page />)
  const opener = screen.getByText('open')
  opener.focus()
  fireEvent.click(opener)
  expect(screen.getByRole('dialog', { name: 'Назва' })).toBeVisible()
  expect(screen.getByLabelText('first')).toHaveFocus()

  screen.getByText('last').focus()
  fireEvent.keyDown(screen.getByText('last'), { key: 'Tab' })
  expect(screen.getByRole('button', { name: 'Закрити' })).toHaveFocus()

  fireEvent.keyDown(document.activeElement!, { key: 'Escape' })
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(opener).toHaveFocus()
})

it('is walked through with the arrows', () => {
  const pick = vi.fn()
  render(
    <Menu
      label="Дії"
      trigger="…"
      items={[
        { key: 'a', label: 'A', onSelect: vi.fn() },
        { key: 'b', label: 'B', onSelect: vi.fn(), disabled: true },
        { key: 'c', label: 'C', onSelect: pick },
      ]}
    />,
  )
  const trigger = screen.getByRole('button', { name: 'Дії' })
  fireEvent.click(trigger)
  expect(screen.getByRole('menuitem', { name: 'A' })).toHaveFocus()
  fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' })
  expect(screen.getByRole('menuitem', { name: 'C' })).toHaveFocus()
  fireEvent.click(document.activeElement!)
  expect(pick).toHaveBeenCalled()
  expect(screen.queryByRole('menu')).toBeNull()
  expect(trigger).toHaveFocus()
})
