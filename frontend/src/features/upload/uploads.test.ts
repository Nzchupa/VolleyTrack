import { act, renderHook } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { videosApi, type Video } from '@/lib/api'

import { startUpload, useUpload } from './uploads'

afterEach(() => vi.restoreAllMocks())

const file = new File(['x'], 'match.mp4')

/** Whether the browser would ask before closing the tab. */
function asksBeforeLeaving() {
  const event = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(event)
  return event.defaultPrevented
}

it('shows progress, warns before leaving and cleans up', async () => {
  let finish: (video: Video) => void = () => {}
  let progress: (pct: number) => void = () => {}
  vi.spyOn(videosApi, 'upload').mockImplementation((_event, _file, onProgress) => {
    progress = onProgress
    return new Promise((resolve) => (finish = resolve))
  })
  const { result } = renderHook(() => useUpload('e1'))
  let done: Promise<Video | null> = Promise.resolve(null)
  act(() => void (done = startUpload('e1', file)))
  act(() => progress(40))
  expect(result.current).toMatchObject({ name: 'match.mp4', progress: 40 })
  expect(asksBeforeLeaving()).toBe(true)

  await act(async () => {
    finish({ id: 'v1' } as Video)
    expect(await done).toEqual({ id: 'v1' })
  })
  expect(result.current).toBeUndefined()
  expect(asksBeforeLeaving()).toBe(false)
})

it('cancelling is not an error', async () => {
  vi.spyOn(videosApi, 'upload').mockImplementation(
    (_event, _file, _onProgress, signal) =>
      new Promise((_resolve, reject) =>
        signal?.addEventListener('abort', () => reject(new Error('aborted'))),
      ),
  )
  const { result } = renderHook(() => useUpload('e2'))
  let done: Promise<Video | null> = Promise.resolve(null)
  act(() => void (done = startUpload('e2', file)))
  await act(async () => {
    result.current?.cancel()
    expect(await done).toBeNull()
  })
  expect(result.current).toBeUndefined()
})
