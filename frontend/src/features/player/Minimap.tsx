import { useEffect, useRef } from 'react'

import { useQuery } from '@tanstack/react-query'

import { positionsApi } from '@/lib/api'
import { COURT_LINES, courtToCanvas } from '@/lib/court'

const WINDOW_S = 20

interface MinimapProps {
  videoId: string
  fps: number
  currentTime: number
}

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

export function Minimap({ videoId, fps, currentTime }: MinimapProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

  const windowStart = Math.floor(currentTime / WINDOW_S) * WINDOW_S
  const positions = useQuery({
    queryKey: ['positions', videoId, windowStart],
    queryFn: () => positionsApi.get(videoId, windowStart, windowStart + WINDOW_S),
  })

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) {
      return
    }
    const rect = canvas.getBoundingClientRect()
    const dpr = window.devicePixelRatio || 1
    canvas.width = Math.max(1, Math.round(rect.width * dpr))
    canvas.height = Math.max(1, Math.round(rect.height * dpr))
    const ctx = canvas.getContext('2d')
    if (!ctx) {
      return
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    const width = rect.width
    const height = rect.height

    drawCourt(ctx, width, height)

    if (positions.data) {
      const frameIdx = Math.round(currentTime * fps)
      const frame = positions.data.frames.find(([idx]) => idx === frameIdx)
      if (frame) {
        const accent = cssVar('--accent')
        const { scale } = courtToCanvas(0, 0, width, height)
        for (const [, x_m, y_m] of frame[1]) {
          const { x, y } = courtToCanvas(x_m, y_m, width, height)
          ctx.fillStyle = accent
          ctx.beginPath()
          ctx.arc(x, y, Math.max(4, scale * 0.5), 0, Math.PI * 2)
          ctx.fill()
        }
      }
    }
  }, [positions.data, currentTime, fps])

  return <canvas ref={canvasRef} className="aspect-[9/18] w-full rounded-lg border border-border" />
}

function drawCourt(ctx: CanvasRenderingContext2D, width: number, height: number) {
  ctx.fillStyle = cssVar('--court-free-zone')
  ctx.fillRect(0, 0, width, height)
  const topLeft = courtToCanvas(0, 18, width, height)
  const bottomRight = courtToCanvas(9, 0, width, height)
  ctx.fillStyle = cssVar('--court-floor')
  ctx.fillRect(topLeft.x, topLeft.y, bottomRight.x - topLeft.x, bottomRight.y - topLeft.y)

  ctx.strokeStyle = cssVar('--court-line')
  ctx.lineWidth = 1
  for (const [x1, y1, x2, y2] of COURT_LINES) {
    const a = courtToCanvas(x1, y1, width, height)
    const b = courtToCanvas(x2, y2, width, height)
    ctx.beginPath()
    ctx.moveTo(a.x, a.y)
    ctx.lineTo(b.x, b.y)
    ctx.stroke()
  }
}
