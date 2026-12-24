import { act, fireEvent, renderHook, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '@/app/providers'
import { storageApi, videosApi, type Video } from '@/lib/api'

import { useUploadVideos } from './useUploadVideos'

const video = new File(['12345678'], 'a.mp4', { type: 'video/mp4' })

describe('useUploadVideos', () => {
  const upload = vi.spyOn(videosApi, 'upload')
  beforeEach(() => {
    upload.mockReset().mockResolvedValue({} as Video)
  })
  const add = () => {
    const { result } = renderHook(useUploadVideos, { wrapper: Providers })
    act(() => void result.current('e1', [video]))
  }

  it('asks first when the disk is too small', async () => {
    vi.spyOn(storageApi, 'disk').mockResolvedValue({ free_bytes: 119, reserve_bytes: 100, drive: null })
    add()
    fireEvent.click(await screen.findByRole('button', { name: 'Усе одно завантажити' }))
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1))
  })

  it('uploads at once with enough space or without an answer about it', async () => {
    vi.spyOn(storageApi, 'disk').mockResolvedValueOnce({ free_bytes: 120, reserve_bytes: 100, drive: null })
    add()
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(1))
    vi.spyOn(storageApi, 'disk').mockRejectedValueOnce(new Error('offline'))
    add()
    await waitFor(() => expect(upload).toHaveBeenCalledTimes(2))
  })
})
