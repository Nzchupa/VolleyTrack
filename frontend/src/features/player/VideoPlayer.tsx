import { useEffect, useRef, useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { Pause, Play, StepBack, StepForward } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { overlayApi } from '@/lib/api'

const WINDOW_S = 20

interface VideoPlayerProps {
  videoId: string
  fps: number
  onTimeChange: (time: number) => void
  seekTo?: { t: number; n: number } | null
}

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

export function VideoPlayer({ videoId, fps, onTimeChange, seekTo }: VideoPlayerProps) {
  const { t } = useTranslation()
  const videoRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [showBoxes, setShowBoxes] = useState(true)
  const [showIds, setShowIds] = useState(true)
  const [currentTime, setCurrentTime] = useState(0)

  const windowStart = Math.floor(currentTime / WINDOW_S) * WINDOW_S
  const overlay = useQuery({
    queryKey: ['overlay', videoId, windowStart],
    queryFn: () => overlayApi.get(videoId, windowStart, windowStart + WINDOW_S),
  })

  useEffect(() => {
    const video = videoRef.current
    if (!video) {
      return
    }
    const onTime = () => {
      const time = video.currentTime
      setCurrentTime(time)
      onTimeChange(time)
      drawOverlay(time)
    }
    video.addEventListener('timeupdate', onTime)
    return () => video.removeEventListener('timeupdate', onTime)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [overlay.data, fps, showBoxes, showIds])

  useEffect(() => {
    if (seekTo && videoRef.current) {
      videoRef.current.currentTime = seekTo.t
    }
  }, [seekTo])

  function drawOverlay(time: number) {
    const canvas = canvasRef.current
    const video = videoRef.current
    if (!canvas || !video || !overlay.data) {
      return
    }
    const ctx = canvas.getContext('2d')
    if (!ctx) {
      return
    }
    const dpr = window.devicePixelRatio || 1
    const width = canvas.clientWidth
    const height = canvas.clientHeight
    if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr)
      canvas.height = Math.round(height * dpr)
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, width, height)
    if (!showBoxes) {
      return
    }

    const frameIdx = Math.round(time * fps)
    const frame = overlay.data.frames.find(([idx]) => idx === frameIdx)
    if (!frame) {
      return
    }
    const vw = video.videoWidth || 1
    const vh = video.videoHeight || 1
    const sx = width / vw
    const sy = height / vh
    const accent = cssVar('--accent')

    for (const [trackId, x1, y1, x2, y2] of frame[1]) {
      ctx.strokeStyle = accent
      ctx.lineWidth = 2
      ctx.strokeRect(x1 * sx, y1 * sy, (x2 - x1) * sx, (y2 - y1) * sy)
      if (showIds) {
        ctx.fillStyle = accent
        ctx.font = '12px system-ui, sans-serif'
        ctx.fillText(trackId, x1 * sx, y1 * sy - 4)
      }
    }
  }

  function togglePlay() {
    const video = videoRef.current
    if (!video) {
      return
    }
    if (video.paused) {
      void video.play()
      setPlaying(true)
    } else {
      video.pause()
      setPlaying(false)
    }
  }

  function step(direction: -1 | 1) {
    const video = videoRef.current
    if (!video) {
      return
    }
    video.pause()
    setPlaying(false)
    const frame = Math.round(video.currentTime * fps) + direction
    video.currentTime = Math.max(0, frame / fps)
    drawOverlay(video.currentTime)
  }

  return (
    <div>
      <div className="relative aspect-video overflow-hidden rounded-lg bg-black">
        <video
          ref={videoRef}
          src={`/api/videos/${videoId}/stream`}
          className="h-full w-full"
          onClick={togglePlay}
        />
        <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 h-full w-full" />
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button variant="outline" size="sm" onClick={togglePlay}>
          {playing ? <Pause size={16} /> : <Play size={16} />}
        </Button>
        <Button variant="outline" size="sm" onClick={() => step(-1)}>
          <StepBack size={16} />
        </Button>
        <Button variant="outline" size="sm" onClick={() => step(1)}>
          <StepForward size={16} />
        </Button>
        <select
          className="h-9 rounded-md border border-input bg-secondary px-2 text-sm"
          value={speed}
          onChange={(event) => {
            const value = Number(event.target.value)
            setSpeed(value)
            if (videoRef.current) {
              videoRef.current.playbackRate = value
            }
          }}
        >
          <option value={0.5}>0.5×</option>
          <option value={1}>1×</option>
          <option value={2}>2×</option>
        </select>
        <label className="flex items-center gap-1 text-sm">
          <input type="checkbox" checked={showBoxes} onChange={(event) => setShowBoxes(event.target.checked)} />
          {t('player.boxes')}
        </label>
        <label className="flex items-center gap-1 text-sm">
          <input type="checkbox" checked={showIds} onChange={(event) => setShowIds(event.target.checked)} />
          {t('player.ids')}
        </label>
      </div>
    </div>
  )
}
