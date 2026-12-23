import { useEffect, useRef } from 'react'

import { useTheme } from '@/app/theme'
import { cssVar, drawFloor, drawLines } from '@/lib/canvas'
import { EXTENDED_COURT, extendedToCanvas } from '@/lib/court'

import { HEAT_TOKENS, heatColor } from './heatScale'

/** The heatmap as a picture with one pixel per cell, north (high y) at the top. */
function heatImage(heatmap: number[][]): HTMLCanvasElement | null {
  const ny = heatmap.length
  const nx = heatmap[0]?.length ?? 0
  const image = document.createElement('canvas')
  const ctx = image.getContext('2d')
  if (!ctx || nx === 0) {
    return null
  }
  image.width = nx
  image.height = ny
  const pixels = ctx.createImageData(nx, ny)
  const stops = HEAT_TOKENS.map(cssVar)
  for (let yi = 0; yi < ny; yi++) {
    for (let xi = 0; xi < nx; xi++) {
      pixels.data.set(heatColor(heatmap[yi][xi], stops), ((ny - 1 - yi) * nx + xi) * 4)
    }
  }
  ctx.putImageData(pixels, 0, 0)
  return image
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
  const { resolvedTheme } = useTheme()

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

    drawFloor(ctx, width, height, extendedToCanvas)

    // Scaled up as one smoothed picture: separate rectangles left a visible grid between them.
    // DE: Als ein geglättetes Bild skaliert; einzelne Rechtecke ergaben ein sichtbares Raster.
    const image = heatImage(heatmap)
    const { scale } = extendedToCanvas(0, 0, width, height)
    if (image) {
      const from = extendedToCanvas(EXTENDED_COURT.x_min, EXTENDED_COURT.y_max, width, height)
      const to = extendedToCanvas(EXTENDED_COURT.x_max, EXTENDED_COURT.y_min, width, height)
      ctx.imageSmoothingEnabled = true
      ctx.imageSmoothingQuality = 'high'
      ctx.drawImage(image, from.x, from.y, to.x - from.x, to.y - from.y)
    }

    drawLines(ctx, width, height, extendedToCanvas)

    // Zone grid columns.
    ctx.strokeStyle = cssVar('--court-line')
    ctx.lineWidth = 1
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
  }, [heatmap, resolvedTheme])

  return <canvas ref={canvasRef} className="aspect-[17/34] w-full rounded-lg border border-border" />
}
