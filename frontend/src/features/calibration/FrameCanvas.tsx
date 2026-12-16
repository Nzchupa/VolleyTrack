import { useEffect, useRef, useState } from 'react'

interface PlacedPoint {
  x_px: number
  y_px: number
}

export interface FrameMarker {
  x_px: number
  y_px: number
  label: string
  // Far side of the net: drawn in the second colour.
  far: boolean
}

interface FrameCanvasProps {
  src: string
  placedPoints: Record<string, PlacedPoint>
  selectedName: string | null
  lines?: number[][][]
  // Players clicked on this frame (feet).
  markers?: FrameMarker[]
  // Any click places (players mode), not only when a court point is selected.
  clickable?: boolean
  onPlace: (x_px: number, y_px: number) => void
}

interface Transform {
  scale: number
  ox: number
  oy: number
}

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

export function FrameCanvas({
  src,
  placedPoints,
  selectedName,
  lines,
  markers,
  clickable = false,
  onPlace,
}: FrameCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [image, setImage] = useState<HTMLImageElement | null>(null)
  const [transform, setTransform] = useState<Transform>({ scale: 1, ox: 0, oy: 0 })
  const dragRef = useRef<{ x: number; y: number; moved: boolean } | null>(null)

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
    const dpr = window.devicePixelRatio || 1
    const width = canvas.clientWidth
    const height = canvas.clientHeight
    if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
      canvas.width = Math.round(width * dpr)
      canvas.height = Math.round(height * dpr)
    }
    const ctx = canvas.getContext('2d')
    if (!ctx) {
      return
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.clearRect(0, 0, width, height)
    ctx.fillStyle = '#000000'
    ctx.fillRect(0, 0, width, height)

    ctx.save()
    ctx.translate(transform.ox, transform.oy)
    ctx.scale(transform.scale, transform.scale)
    ctx.drawImage(image, 0, 0)

    const accent = cssVar('--accent')
    for (const point of Object.values(placedPoints)) {
      ctx.strokeStyle = accent
      ctx.lineWidth = 2 / transform.scale
      ctx.beginPath()
      ctx.arc(point.x_px, point.y_px, 6 / transform.scale, 0, Math.PI * 2)
      ctx.stroke()
      ctx.beginPath()
      ctx.moveTo(point.x_px - 10 / transform.scale, point.y_px)
      ctx.lineTo(point.x_px + 10 / transform.scale, point.y_px)
      ctx.moveTo(point.x_px, point.y_px - 10 / transform.scale)
      ctx.lineTo(point.x_px, point.y_px + 10 / transform.scale)
      ctx.stroke()
    }
    for (const line of lines ?? []) {
      const [a, b] = line
      ctx.strokeStyle = cssVar('--warning')
      ctx.lineWidth = 2 / transform.scale
      ctx.beginPath()
      ctx.moveTo(a[0], a[1])
      ctx.lineTo(b[0], b[1])
      ctx.stroke()
    }
    for (const marker of markers ?? []) {
      // Ring at the feet and the label above it, readable at any zoom.
      const colour = cssVar(marker.far ? '--warning' : '--accent')
      const r = 9 / transform.scale
      const labelY = marker.y_px - r - 4 / transform.scale
      ctx.strokeStyle = colour
      ctx.lineWidth = 3 / transform.scale
      ctx.beginPath()
      ctx.arc(marker.x_px, marker.y_px, r, 0, Math.PI * 2)
      ctx.stroke()
      ctx.font = `bold ${14 / transform.scale}px system-ui, sans-serif`
      ctx.textAlign = 'center'
      ctx.lineWidth = 4 / transform.scale
      ctx.strokeStyle = cssVar('--bg')
      ctx.strokeText(marker.label, marker.x_px, labelY)
      ctx.fillStyle = colour
      ctx.fillText(marker.label, marker.x_px, labelY)
      ctx.textAlign = 'start'
    }
    ctx.restore()
  }, [image, transform, placedPoints, lines, markers])

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !image) {
      return
    }
    const fit = Math.min(
      canvas.clientWidth / image.naturalWidth,
      canvas.clientHeight / image.naturalHeight,
    )
    setTransform({
      scale: fit,
      ox: (canvas.clientWidth - image.naturalWidth * fit) / 2,
      oy: (canvas.clientHeight - image.naturalHeight * fit) / 2,
    })
  }, [image])

  function onWheel(event: React.WheelEvent) {
    event.preventDefault()
    const rect = canvasRef.current!.getBoundingClientRect()
    const mx = event.clientX - rect.left
    const my = event.clientY - rect.top
    const factor = event.deltaY < 0 ? 1.1 : 1 / 1.1
    setTransform((prev) => {
      const scale = Math.min(8, Math.max(0.05, prev.scale * factor))
      const k = scale / prev.scale
      return { scale, ox: mx - (mx - prev.ox) * k, oy: my - (my - prev.oy) * k }
    })
  }

  function onMouseDown(event: React.MouseEvent) {
    dragRef.current = { x: event.clientX, y: event.clientY, moved: false }
  }

  function onMouseMove(event: React.MouseEvent) {
    if (!dragRef.current) {
      return
    }
    const dx = event.clientX - dragRef.current.x
    const dy = event.clientY - dragRef.current.y
    if (!dragRef.current.moved && Math.abs(dx) + Math.abs(dy) > 3) {
      dragRef.current.moved = true
    }
    if (dragRef.current.moved) {
      setTransform((prev) => ({ ...prev, ox: prev.ox + dx, oy: prev.oy + dy }))
      dragRef.current = { x: event.clientX, y: event.clientY, moved: true }
    }
  }

  function onMouseUp(event: React.MouseEvent) {
    if (!dragRef.current) {
      return
    }
    if (!dragRef.current.moved && (selectedName || clickable)) {
      const rect = canvasRef.current!.getBoundingClientRect()
      const mx = event.clientX - rect.left
      const my = event.clientY - rect.top
      onPlace((mx - transform.ox) / transform.scale, (my - transform.oy) / transform.scale)
    }
    dragRef.current = null
  }

  return (
    <canvas
      ref={canvasRef}
      className="aspect-video w-full cursor-crosshair rounded-lg"
      onWheel={onWheel}
      onMouseDown={onMouseDown}
      onMouseMove={onMouseMove}
      onMouseUp={onMouseUp}
      onMouseLeave={() => {
        dragRef.current = null
      }}
    />
  )
}
