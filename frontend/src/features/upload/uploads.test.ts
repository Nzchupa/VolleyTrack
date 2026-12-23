import { act, renderHook } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import { videosApi, type Video } from '@/lib/api'

import { startUpload, useUploads } from './uploads'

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
  const { result } = renderHook(() => useUploads('e1'))
  let done: Promise<Video | null> = Promise.resolve(null)
  act(() => void (done = startUpload('e1', file)))
  act(() => progress(40))
  expect(result.current).toMatchObject([{ name: 'match.mp4', progress: 40 }])
  expect(asksBeforeLeaving()).toBe(true)

  await act(async () => {
    finish({ id: 'v1' } as Video)
    expect(await done).toEqual({ id: 'v1' })
  })
  expect(result.current).toEqual([])
  expect(asksBeforeLeaving()).toBe(false)
})

it('cancelling is not an error', async () => {
  vi.spyOn(videosApi, 'upload').mockImplementation(
    (_event, _file, _onProgress, signal) =>
      new Promise((_resolve, reject) =>
        signal?.addEventListener('abort', () => reject(new Error('aborted'))),
      ),
  )
  const { result } = renderHook(() => useUploads('e2'))
  let done: Promise<Video | null> = Promise.resolve(null)
  act(() => void (done = startUpload('e2', file)))
  await act(async () => {
    result.current[0].cancel()
    expect(await done).toBeNull()
  })
  expect(result.current).toEqual([])
})

it('sends several files one after another and skips a cancelled one', async () => {
  const finish: Record<string, () => void> = {}
  const upload = vi.spyOn(videosApi, 'upload').mockImplementation(
    (_event, sent) =>
      new Promise((resolve) => (finish[sent.name] = () => resolve({ id: sent.name } as Video))),
  )
  const { result } = renderHook(() => useUploads('e3'))
  let all: Promise<(Video | null)[]> = Promise.resolve([])
  await act(async () => {
    all = Promise.all(['1', '2', '3'].map((name) => startUpload('e3', new File(['x'], name))))
  })
  expect(result.current.map((item) => item.progress)).toEqual([0, null, null])
  expect(upload).toHaveBeenCalledTimes(1)

  await act(async () => result.current[1].cancel())
  await act(async () => finish['1']())
  expect(upload.mock.calls.map(([, sent]) => sent.name)).toEqual(['1', '3'])
  await act(async () => {
    finish['3']()
    expect((await all).map((video) => video?.id)).toEqual(['1', undefined, '3'])
  })
  expect(result.current).toEqual([])
})
