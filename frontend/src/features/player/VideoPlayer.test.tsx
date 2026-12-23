import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import '@/i18n'
import { overlayApi, teamsApi } from '@/lib/api'

import { VideoPlayer } from './VideoPlayer'

const rallies = [
  { id: 'one', frame_start: 100, frame_end: 200 },
  { id: 'two', frame_start: 500, frame_end: 600 },
] as never

describe('VideoPlayer, rallies only', () => {
  let paused = false
  let video: HTMLVideoElement

  function open() {
    const view = render(
      <QueryClientProvider client={new QueryClient()}>
        <VideoPlayer videoId="v" fps={10} rallies={rallies} onTimeChange={() => {}} />
      </QueryClientProvider>,
    )
    video = view.container.querySelector('video')!
    Object.defineProperty(video, 'paused', { get: () => paused })
    Object.defineProperty(video, 'seeking', { get: () => false })
    video.pause = vi.fn(() => void (paused = true))
    return view
  }
  function playAt(time: number) {
    video.currentTime = time
    fireEvent.timeUpdate(video)
    return video.currentTime
  }

  beforeEach(() => {
    paused = false
    window.localStorage.clear()
    vi.spyOn(overlayApi, 'get').mockResolvedValue({ fps: 10, frames: [], tracks: {} })
    vi.spyOn(teamsApi, 'list').mockResolvedValue([])
  })
  afterEach(() => vi.restoreAllMocks())

  it('jumps over the pause, stops after the last rally, and is remembered', () => {
    const { unmount } = open()
    expect(playAt(30)).toBe(30)
    fireEvent.click(screen.getByRole('checkbox', { name: /Лише розіграші/ }))
    expect(playAt(15)).toBe(15)
    expect(playAt(22.1)).toBe(49)
    expect(playAt(61)).toBe(61)
    expect(video.pause).not.toHaveBeenCalled()
    playAt(62.2)
    expect(video.pause).toHaveBeenCalledTimes(1)
    // Started again after the end: it plays.
    paused = false
    playAt(63)
    expect(video.pause).toHaveBeenCalledTimes(1)
    unmount()
    open()
    expect(playAt(30)).toBe(49)
  })

  it('leaves a paused video where it is', () => {
    open()
    fireEvent.click(screen.getByRole('checkbox', { name: /Лише розіграші/ }))
    paused = true
    expect(playAt(30)).toBe(30)
  })
})
