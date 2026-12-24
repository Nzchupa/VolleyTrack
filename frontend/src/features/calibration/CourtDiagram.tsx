import { useEffect, useRef } from 'react'

import { useTheme } from '@/app/theme'
import { cssVar } from '@/lib/canvas'
import { COURT_LINES, COURT_POINTS, courtToCanvas } from '@/lib/court'

export interface CourtPlayer {
  x_m: number
  y_m: number
  label: string
  far: boolean
}

interface CourtDiagramProps {
  placedNames: Set<string>
  selectedName: string | null
  // Players clicked on the frame, projected onto the court (players mode).
  players?: CourtPlayer[]
  /** Part of the floor the camera sees, in court metres. */
  visible?: number[][]
}

export function CourtDiagram({ placedNames, selectedName, players, visible }: CourtDiagramProps) {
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
    const { scale } = courtToCanvas(0, 0, width, height)

    // Free zone + floor.
    ctx.fillStyle = cssVar('--court-free-zone')
    ctx.fillRect(0, 0, width, height)
    const topLeft = courtToCanvas(0, 18, width, height)
    const bottomRight = courtToCanvas(9, 0, width, height)
    ctx.fillStyle = cssVar('--court-floor')
    ctx.fillRect(topLeft.x, topLeft.y, bottomRight.x - topLeft.x, bottomRight.y - topLeft.y)

    // What the camera does not see gets no statistics, so it is worth knowing beforehand.
    // DE: Was die Kamera nicht sieht, bekommt keine Statistik; gut, das vorher zu wissen.
    if (visible && visible.length > 2) {
      ctx.save()
      ctx.globalAlpha = 0.25
      ctx.fillStyle = cssVar('--accent')
      ctx.beginPath()
      for (const [x_m, y_m] of visible) {
        const { x, y } = courtToCanvas(x_m, y_m, width, height)
        ctx.lineTo(x, y)
      }
      ctx.fill()
      ctx.restore()
    }

    // Lines.
    ctx.strokeStyle = cssVar('--court-line')
    ctx.lineWidth = Math.max(1, scale * 0.08)
    for (const [x1, y1, x2, y2] of COURT_LINES) {
      const a = courtToCanvas(x1, y1, width, height)
      const b = courtToCanvas(x2, y2, width, height)
      ctx.beginPath()
      ctx.moveTo(a.x, a.y)
      ctx.lineTo(b.x, b.y)
      ctx.stroke()
    }

    // Net (thicker).
    ctx.strokeStyle = cssVar('--court-net')
    ctx.lineWidth = Math.max(2, scale * 0.2)
    const netA = courtToCanvas(0, 9, width, height)
    const netB = courtToCanvas(9, 9, width, height)
    ctx.beginPath()
    ctx.moveTo(netA.x, netA.y)
    ctx.lineTo(netB.x, netB.y)
    ctx.stroke()

    // Catalog points.
    const accent = cssVar('--accent')
    const radius = Math.max(4, scale * 0.5)
    for (const point of COURT_POINTS) {
      const { x, y } = courtToCanvas(point.x_m, point.y_m, width, height)
      const placed = placedNames.has(point.name)
      const selected = selectedName === point.name
      if (placed) {
        ctx.fillStyle = accent
        ctx.beginPath()
        ctx.arc(x, y, radius, 0, Math.PI * 2)
        ctx.fill()
      } else {
        ctx.fillStyle = cssVar('--text-muted')
        ctx.beginPath()
        ctx.arc(x, y, radius * 0.6, 0, Math.PI * 2)
        ctx.fill()
      }
      if (selected) {
        // Kept inside the picture: the corners lie on its edge.
        // DE: Im Bild gehalten: die Ecken liegen auf dem Rand.
        const ring = radius * 1.6
        const inside = (value: number, size: number) =>
          Math.min(size - ring - 2, Math.max(ring + 2, value))
        ctx.strokeStyle = cssVar('--warning')
        ctx.lineWidth = 3
        ctx.beginPath()
        ctx.arc(inside(x, width), inside(y, height), ring, 0, Math.PI * 2)
        ctx.stroke()
      }
    }

    for (const player of players ?? []) {
      const { x, y } = courtToCanvas(player.x_m, player.y_m, width, height)
      ctx.fillStyle = cssVar(player.far ? '--warning' : '--accent')
      ctx.beginPath()
      ctx.arc(x, y, Math.max(7, scale * 0.45), 0, Math.PI * 2)
      ctx.fill()
      ctx.fillStyle = cssVar('--on-accent')
      ctx.font = `bold ${Math.max(9, Math.round(scale * 0.5))}px system-ui, sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(player.label, x, y)
      ctx.textAlign = 'start'
      ctx.textBaseline = 'alphabetic'
    }
  }, [placedNames, selectedName, players, visible, resolvedTheme])

  return <canvas ref={canvasRef} className="aspect-[9/18] w-full" />
}
