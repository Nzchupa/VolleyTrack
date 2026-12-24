import { useRef } from 'react'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '@/i18n'
import type { PlayerControls } from '@/features/player/VideoPlayer'
import { actionsApi, eventsApi, playersApi, teamsApi } from '@/lib/api'

import { ActionPanel } from './ActionPanel'
import { useActionTagging } from './useActionTagging'

const video = { playing: true, time: 12.34 }
const controls: PlayerControls = {
  time: () => video.time,
  playing: () => video.playing,
  play: () => void (video.playing = true),
  pause: () => void (video.playing = false),
}
const seven = { id: '3', info: { label: '7', number: 7, team_id: 'a' } }
const unnamed = { id: '4', info: { label: 'A2', identity: 'A2', number: null, team_id: 'a' } }

function Harness() {
  const tagging = useActionTagging('v', 10, useRef(controls))
  return (
    <>
      <button onClick={() => tagging.pick(seven, false)}>pick 7</button>
      <button onClick={() => tagging.pick(unnamed, false)}>pick A2</button>
      <button onClick={() => tagging.assigned({ teamId: 'a', number: 5 })}>assign 5</button>
      <input aria-label="field" />
      <ActionPanel
        eventId="e"
        videoId="v"
        fps={10}
        currentTime={12}
        rallies={[{ id: 'r', frame_start: 100, frame_end: 200 } as never]}
        tagging={tagging}
        onSeek={() => {}}
      />
    </>
  )
}

const press = (code: string, target: Element = document.body) => fireEvent.keyDown(target, { code })
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }))

describe('ActionPanel', () => {
  beforeEach(() => {
    window.localStorage.setItem('volleytrack.actionPanel', 'true')
    video.playing = true
    vi.spyOn(eventsApi, 'get').mockResolvedValue({ id: 'e', team_a_id: 'a', team_b_id: 'b' } as never)
    vi.spyOn(teamsApi, 'list').mockResolvedValue([
      { id: 'a', name: 'Ми', color_primary: '#22c55e' },
      { id: 'b', name: 'Вони', color_primary: '#ef4444' },
    ] as never)
    vi.spyOn(playersApi, 'list').mockImplementation(async (team) =>
      team === 'b' ? [{ id: 'p', team_id: 'b', number: 9 }] : [],
    )
    vi.spyOn(actionsApi, 'list').mockResolvedValue([
      { id: 'in', video_id: 'v', frame_idx: 220, kind: 'block', team_id: 'a', number: 1 },
      {
        id: 'auto:r:0',
        video_id: 'v',
        frame_idx: 150,
        kind: 'set',
        team_id: 'b',
        number: 9,
        source: 'auto',
        confidence: 0.4,
      },
      { id: 'out', video_id: 'v', frame_idx: 900, kind: 'serve', team_id: 'b', number: null },
    ])
    vi.spyOn(actionsApi, 'create').mockImplementation(async (_, data) => ({
      id: 'new',
      video_id: 'v',
      ...data,
    }))
    vi.spyOn(actionsApi, 'remove').mockResolvedValue(undefined)
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Harness />
      </QueryClientProvider>,
    )
  })
  afterEach(() => vi.restoreAllMocks())

  const saved = (kind: string, number: number | null, team_id = 'a') =>
    waitFor(() =>
      expect(actionsApi.create).toHaveBeenCalledWith('v', { frame_idx: 123, kind, team_id, number }),
    )

  it('takes a key, waits for the player, then plays on and can be undone', async () => {
    press('Digit1')
    press('Digit3')
    expect(screen.getByText(/^Атака, 0:12: хто це був/)).toBeVisible()
    expect(video.playing).toBe(false)
    click('pick 7')
    await saved('attack', 7)
    expect(video.playing).toBe(true)
    expect(await screen.findByText('Записано: Атака, Ми №7, 0:12')).toBeVisible()
    click('Скасувати')
    await waitFor(() => expect(vi.mocked(actionsApi.remove).mock.calls[0][0]).toBe('new'))
  })

  it('takes a player first, and the next key does not go to the same one again', async () => {
    click('pick 7')
    press('Numpad5')
    await saved('ace', 7)
    press('Digit6')
    expect(screen.getByText(/^Помилка, 0:12: хто це був/)).toBeVisible()
    expect(actionsApi.create).toHaveBeenCalledTimes(1)
  })

  it('uses the number just given to an unnamed player', async () => {
    press('Digit2')
    click('pick A2')
    expect(screen.getByText(/впишіть номер/)).toBeVisible()
    expect(actionsApi.create).not.toHaveBeenCalled()
    click('assign 5')
    await saved('reception', 5)
  })

  it('offers numbers for players nobody can click, or only the team', async () => {
    press('Digit4')
    fireEvent.click(await screen.findByRole('button', { name: 'Вони №9' }))
    await saved('block', 9, 'b')
    press('Digit6')
    fireEvent.click(screen.getAllByRole('button', { name: 'Без номера' })[0])
    await saved('error', null)
  })

  it('leaves typing alone and forgets the action on Esc', async () => {
    press('Digit1', screen.getByLabelText('field'))
    expect(screen.queryByText(/хто це був/)).toBeNull()
    press('Digit1')
    fireEvent.keyDown(document.body, { key: 'Escape' })
    expect(screen.queryByText(/хто це був/)).toBeNull()
    expect(video.playing).toBe(true)
    expect(actionsApi.create).not.toHaveBeenCalled()
  })

  it('confirms or takes away an action the program found', async () => {
    const tag = '0:15 · Пас · Вони №9'
    expect(await screen.findByText('авто, не певно')).toBeVisible()
    click(`Підтвердити: ${tag}`)
    const found = { frame_idx: 150, team_id: 'b', number: 9 }
    await waitFor(() =>
      expect(actionsApi.create).toHaveBeenCalledWith('v', { ...found, kind: 'set' }),
    )
    await waitFor(() => expect(screen.getByRole('button', { name: `Прибрати позначку: ${tag}` })).toBeEnabled())
    click(`Прибрати позначку: ${tag}`)
    await waitFor(() =>
      expect(actionsApi.create).toHaveBeenCalledWith('v', { ...found, kind: 'none' }),
    )
    expect(actionsApi.remove).not.toHaveBeenCalled()
  })

  it('lists the actions of the rally, all of them on request', async () => {
    expect(await screen.findByText('0:22 · Блок · Ми №1')).toBeVisible()
    expect(screen.queryByText(/Подача · Вони/)).toBeNull()
    click('Показати всі (3)')
    expect(screen.getByText('1:30 · Подача · Вони')).toBeVisible()
  })

  it('folds away and comes back with a key', async () => {
    click('Сховати')
    expect(screen.queryByRole('button', { name: /Подача/ })).toBeNull()
    expect(window.localStorage.getItem('volleytrack.actionPanel')).toBe('false')
    press('Digit1')
    expect(await screen.findByRole('button', { name: /Подача/ })).toBeVisible()
    // Folding away drops the open question, so the next key opens the panel again.
    click('Сховати')
    press('Digit1')
    expect(await screen.findByText(/хто це був/)).toBeVisible()
  })
})
