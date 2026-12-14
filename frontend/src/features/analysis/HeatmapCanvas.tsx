import { useEffect, useRef } from 'react'

import { COURT_LINES, extendedToCanvas } from '@/lib/court'

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

function heatColor(value: number): string {
  const hue = 120 - value * 120
  return `hsla(${hue}, 70%, 45%, 0.85)`
}

const ZONE_LABELS: [number, number, string][] = [
  [1.5, 3, '5'],
  [4.5, 3, '6'],
  [7.5, 3, '1'],
  [1.5, 7.5, '4'],
  [4.5, 7.5, '3'],
  [7.5, 7.5, '2'],
  [1.5, 10.5, '2'],
  [4.5, 10.5, '3'],
  [7.5, 10.5, '4'],
  [1.5, 15, '1'],
  [4.5, 15, '6'],
  [7.5, 15, '5'],
]

export function HeatmapCanvas({ heatmap }: { heatmap: number[][] }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)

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

    // Heatmap cells (array covers the extended court, 0.25 m cells).
    const ny = heatmap.length
    const nx = heatmap[0]?.length ?? 0
    const { scale } = extendedToCanvas(0, 0, width, height)
    const cell = 0.25 * scale
    for (let yi = 0; yi < ny; yi++) {
      for (let xi = 0; xi < nx; xi++) {
        const value = heatmap[yi][xi]
        if (value > 0) {
          const { x, y } = extendedToCanvas(-4 + xi * 0.25, -8 + (yi + 1) * 0.25, width, height)
          ctx.fillStyle = heatColor(value)
          ctx.fillRect(x, y, cell, cell)
        }
      }
    }

    // Court lines.
    ctx.strokeStyle = cssVar('--court-line')
    ctx.lineWidth = 1
    for (const [x1, y1, x2, y2] of COURT_LINES) {
      const a = extendedToCanvas(x1, y1, width, height)
      const b = extendedToCanvas(x2, y2, width, height)
      ctx.beginPath()
      ctx.moveTo(a.x, a.y)
      ctx.lineTo(b.x, b.y)
      ctx.stroke()
    }

    // Zone grid columns.
    for (const x of [3, 6]) {
      const a = extendedToCanvas(x, 0, width, height)
      const b = extendedToCanvas(x, 18, width, height)
      ctx.beginPath()
      ctx.moveTo(a.x, a.y)
      ctx.lineTo(b.x, b.y)
      ctx.stroke()
    }

    // Zone numbers.
    ctx.fillStyle = cssVar('--text')
    ctx.font = `${Math.max(8, scale * 0.9)}px system-ui, sans-serif`
    ctx.textAlign = 'center'
    ctx.textBaseline = 'middle'
    for (const [x, y, label] of ZONE_LABELS) {
      const { x: px, y: py } = extendedToCanvas(x, y, width, height)
      ctx.fillText(label, px, py)
    }
  }, [heatmap])

  return <canvas ref={canvasRef} className="aspect-[17/34] w-full rounded-lg border border-border" />
}
