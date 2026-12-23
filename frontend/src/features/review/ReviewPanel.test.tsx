import { useImperativeHandle, type Ref } from 'react'

import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import type { PlayerControls } from '@/features/player/VideoPlayer'
import {
  actionsApi,
  eventsApi,
  playersApi,
  ralliesApi,
  reviewApi,
  teamsApi,
  type DoubtfulRally,
} from '@/lib/api'

import { ReviewPanel } from './ReviewPanel'

const player: { playing: boolean; seek: number; tick?: (time: number) => void } = {
  playing: false,
  seek: 0,
}
vi.mock('@/features/player/VideoPlayer', () => ({
  VideoPlayer: (props: {
    controls: Ref<PlayerControls>
    seekTo: { t: number }
    onTimeChange: (time: number) => void
  }) => {
    player.seek = props.seekTo.t
    // Like the real one: the handler of the first render stays.
    // DE: Wie der echte: der Handler des ersten Renders bleibt.
    player.tick ??= props.onTimeChange
    useImperativeHandle(props.controls, () => ({
      time: () => 0,
      playing: () => player.playing,
      play: () => void (player.playing = true),
      pause: () => void (player.playing = false),
    }))
    return <video />
  },
}))

const rally = (no: number, more: Partial<DoubtfulRally> = {}): DoubtfulRally => ({
  id: `r${no}`,
  no,
  video_id: 'v',
  fps: 10,
  frame_start: no * 100,
  frame_end: no * 100 + 50,
  set_no: 1,
  points_before: [no, 0],
  point_team_id: 'a',
  winner_by: 'next_serve',
  result: 'out',
  reasons: ['conflict'],
  ...more,
})

describe('ReviewPanel', () => {
  let open: DoubtfulRally[]

  beforeEach(() => {
    player.tick = undefined
    open = [rally(2), rally(5, { point_team_id: null, reasons: ['no_winner'], result: null })]
    vi.spyOn(eventsApi, 'get').mockResolvedValue({ id: 'e', team_a_id: 'a', team_b_id: 'b' } as never)
    vi.spyOn(teamsApi, 'list').mockResolvedValue([
      { id: 'c', name: 'Чужі', color_primary: '#000000' },
      { id: 'b', name: 'Вони', color_primary: '#ef4444' },
      { id: 'a', name: 'Ми', color_primary: '#22c55e' },
    ] as never)
    vi.spyOn(playersApi, 'list').mockResolvedValue([])
    vi.spyOn(actionsApi, 'list').mockResolvedValue([])
    vi.spyOn(ralliesApi, 'list').mockResolvedValue([])
    vi.spyOn(reviewApi, 'event').mockImplementation(async () => ({
      event_id: 'e',
      team_a_id: 'a',
      team_b_id: 'b',
      needs_teams: false,
      rallies: 9,
      reviewed: 2 - open.length,
      doubtful: open,
    }))
    vi.spyOn(reviewApi, 'answer').mockImplementation(async (id) => {
      open = open.filter((item) => item.id !== id)
    })
    vi.spyOn(reviewApi, 'takeBack').mockResolvedValue(undefined)
    render(
      <Providers>
        <ReviewPanel eventId="e" onClose={() => {}} />
      </Providers>,
    )
  })
  afterEach(() => vi.restoreAllMocks())

  const heading = (no: number) => screen.findByRole('heading', { name: `Розіграш №${no}` })
  const press = (code: string, key = code) => fireEvent.keyDown(document.activeElement!, { code, key })
  const click = (name: RegExp) => fireEvent.click(screen.getByRole('button', { name }))

  it('plays a rally, takes one click and goes on to the next', async () => {
    await heading(2)
    expect(screen.queryByText('Чужі')).toBeNull()
    expect(screen.getByText(/далі подає Ми/)).toBeTruthy()
    expect([player.seek, player.playing]).toEqual([19, true])
    act(() => player.tick!(27.1))
    expect(player.playing).toBe(false)

    click(/^Вони/)
    await heading(5)
    expect(reviewApi.answer).toHaveBeenCalledWith('r2', { verdict: 'point', point_team_id: 'b' })
    act(() => player.tick!(50))
    expect([player.seek, player.playing]).toEqual([49, true])
    // Nobody is suggested here, so there is nothing to agree with, and Enter does not press
    // the button of the last answer again.
    // DE: Hier gibt es keinen Vorschlag; Enter drückt auch nicht den letzten Knopf erneut.
    expect(screen.queryByRole('button', { name: /Усе правильно/ })).toBeNull()
    press('Enter')
    press('KeyQ')
    await screen.findByText(/Готово/)
    expect(vi.mocked(reviewApi.answer).mock.calls).toHaveLength(2)
    expect(reviewApi.answer).toHaveBeenLastCalledWith('r5', { verdict: 'point', point_team_id: 'a' })

    click(/Скасувати відповідь \(№5\)/)
    await heading(5)
    expect(reviewApi.takeBack).toHaveBeenCalledWith('r5')
  })

  it('confirms everything with Enter, skips and comes back', async () => {
    await heading(2)
    press('KeyS')
    await heading(5)
    click(/переграли/)
    await screen.findByText(/Пропущено розіграшів: 1/)
    expect(reviewApi.answer).toHaveBeenCalledWith('r5', { verdict: 'no_point' })
    click(/Повернутися/)
    await heading(2)
    press('Enter')
    await waitFor(() =>
      expect(reviewApi.answer).toHaveBeenLastCalledWith('r2', {
        verdict: 'point',
        point_team_id: 'a',
        actions_checked: true,
      }),
    )
  })
})
