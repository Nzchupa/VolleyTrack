import { useEffect, useRef, useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Dialog } from '@/components/ui/dialog'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { eventsApi, videosApi, type Video } from '@/lib/api'

interface EyedropperProps {
  open: boolean
  onClose: () => void
  onPick: (color: string) => void
}

function EyedropperFrame({ src, onPick }: { src: string; onPick: (color: string) => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [image, setImage] = useState<HTMLImageElement | null>(null)

  useEffect(() => {
    const img = new Image()
    img.onload = () => setImage(img)
    img.src = src
    return () => {
      img.onload = null
    }
  }, [src])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !image) {
      return
    }
    canvas.width = image.naturalWidth
    canvas.height = image.naturalHeight
    const ctx = canvas.getContext('2d')
    if (ctx) {
      ctx.drawImage(image, 0, 0)
    }
  }, [image])

  function onClick(event: React.MouseEvent<HTMLCanvasElement>) {
    const canvas = canvasRef.current
    if (!canvas) {
      return
    }
    const rect = canvas.getBoundingClientRect()
    const x = Math.floor(((event.clientX - rect.left) / rect.width) * canvas.width)
    const y = Math.floor(((event.clientY - rect.top) / rect.height) * canvas.height)
    const pixel = canvas.getContext('2d')?.getImageData(x, y, 1, 1).data
    if (pixel) {
      const hex = `#${[pixel[0], pixel[1], pixel[2]]
        .map((value) => value.toString(16).padStart(2, '0'))
        .join('')}`
      onPick(hex)
    }
  }

  return <canvas ref={canvasRef} onClick={onClick} className="w-full cursor-crosshair rounded-lg" />
}

export function Eyedropper({ open, onClose, onPick }: EyedropperProps) {
  const { t } = useTranslation()
  const [videoId, setVideoId] = useState('')
  const [frameIdx, setFrameIdx] = useState(0)

  const events = useQuery({ queryKey: ['events'], queryFn: () => eventsApi.list() })
  const videos = useQuery({
    queryKey: ['all-videos', events.data],
    queryFn: async () => {
      const result: Video[] = []
      for (const event of events.data ?? []) {
        result.push(...(await videosApi.list(event.id)))
      }
      return result
    },
    enabled: !!events.data,
  })

  const video = videos.data?.find((item) => item.id === videoId)
  const maxFrames = Math.max(0, Math.round((video?.duration_s ?? 0) * (video?.fps ?? 25)))

  return (
    <Dialog open={open} onClose={onClose} title={t('teams.eyedropper')}>
      <div className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor="eyedropper-video">{t('eyedropper.video')}</Label>
          <Select id="eyedropper-video" value={videoId} onChange={(event) => setVideoId(event.target.value)}>
            <option value="">—</option>
            {videos.data?.map((item) => (
              <option key={item.id} value={item.id}>
                {item.original_filename}
              </option>
            ))}
          </Select>
        </div>

        {video && (
          <div className="space-y-2">
            <Label htmlFor="eyedropper-frame">{t('eyedropper.frame')}</Label>
            <input
              id="eyedropper-frame"
              type="range"
              min={0}
              max={maxFrames}
              value={frameIdx}
              onChange={(event) => setFrameIdx(Number(event.target.value))}
              className="w-full"
            />
            <EyedropperFrame
              src={`/api/videos/${video.id}/frame?idx=${frameIdx}`}
              onPick={(color) => {
                onPick(color)
                onClose()
              }}
            />
          </div>
        )}
      </div>
    </Dialog>
  )
}
