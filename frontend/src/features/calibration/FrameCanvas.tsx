import { useEffect, useRef, useState } from 'react'

import { useTranslation } from 'react-i18next'

import { useTheme } from '@/app/theme'
import { ErrorState } from '@/components/ErrorState'
import { cssVar } from '@/lib/canvas'

// While the slider moves, only the frame it rests on is fetched.
// DE: Während der Regler läuft, wird nur das Bild geladen, auf dem er stehen bleibt.
const LOAD_DELAY_MS = 150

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
  // Found by the program, not confirmed yet: dashed ring.
  suggested?: boolean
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
  const { t } = useTranslation()
  const { resolvedTheme } = useTheme()
  const [loaded, setLoaded] = useState<{ src: string; image: HTMLImageElement } | null>(null)
  const [failedSrc, setFailedSrc] = useState<string | null>(null)
  const [attempt, setAttempt] = useState(0)
  const image = loaded?.image ?? null
  // Until the new frame is there the old one stays visible, but a click on it would be
  // saved for a frame the user has not seen.
  // DE: Bis das neue Bild da ist, bleibt das alte sichtbar; ein Klick darauf würde aber für
  // ein nie gesehenes Bild gespeichert.
  const ready = loaded?.src === src
  const failed = failedSrc === src
  const [transform, setTransform] = useState<Transform>({ scale: 1, ox: 0, oy: 0 })
  const firstRef = useRef(true)
  const dragRef = useRef<{ x: number; y: number; moved: boolean } | null>(null)

  useEffect(() => {
    const img = new Image()
    img.onload = () => setLoaded({ src, image: img })
    img.onerror = () => setFailedSrc(src)
    const timer = setTimeout(
      () => {
        img.src = src
      },
      firstRef.current ? 0 : LOAD_DELAY_MS,
    )
    firstRef.current = false
    return () => {
      clearTimeout(timer)
      img.onload = null
      img.onerror = null
      // Cancels the request of a frame that is no longer wanted.
      // DE: Bricht die Anfrage eines nicht mehr benötigten Bildes ab.
      img.src = ''
    }
  }, [src, attempt])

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
      ctx.strokeStyle = cssVar('--warning')
      ctx.lineWidth = 2 / transform.scale
      ctx.beginPath()
      // More than two points when the lens bends the line.
      // DE: Mehr als zwei Punkte, wenn die Linse die Linie krümmt.
      line.forEach(([x, y], index) => (index ? ctx.lineTo(x, y) : ctx.moveTo(x, y)))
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
      ctx.setLineDash(marker.suggested ? [4 / transform.scale, 4 / transform.scale] : [])
      ctx.arc(marker.x_px, marker.y_px, r, 0, Math.PI * 2)
      ctx.stroke()
      ctx.setLineDash([])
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
  }, [image, transform, placedPoints, lines, markers, resolvedTheme])

  // Fit once per image size: another frame of the same video keeps the zoom.
  // DE: Einmal je Bildgröße einpassen: ein anderes Bild desselben Videos behält den Zoom.
  const naturalWidth = image?.naturalWidth
  const naturalHeight = image?.naturalHeight
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas || !naturalWidth || !naturalHeight) {
      return
    }
    const fit = Math.min(
      canvas.clientWidth / naturalWidth,
      canvas.clientHeight / naturalHeight,
    )
    setTransform({
      scale: fit,
      ox: (canvas.clientWidth - naturalWidth * fit) / 2,
      oy: (canvas.clientHeight - naturalHeight * fit) / 2,
    })
  }, [naturalWidth, naturalHeight])

  // React listens to wheel passively, so preventDefault() there is ignored and the page
  // scrolled away while zooming.
  // DE: React hört passiv auf wheel; preventDefault() wirkt dort nicht und die Seite
  // scrollte beim Zoomen mit.
  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) {
      return
    }
    const onWheel = (event: WheelEvent) => {
      event.preventDefault()
      const rect = canvas.getBoundingClientRect()
      const mx = event.clientX - rect.left
      const my = event.clientY - rect.top
      const factor = event.deltaY < 0 ? 1.1 : 1 / 1.1
      setTransform((prev) => {
        const scale = Math.min(8, Math.max(0.05, prev.scale * factor))
        const k = scale / prev.scale
        return { scale, ox: mx - (mx - prev.ox) * k, oy: my - (my - prev.oy) * k }
      })
    }
    canvas.addEventListener('wheel', onWheel, { passive: false })
    return () => canvas.removeEventListener('wheel', onWheel)
  }, [])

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
    if (ready && !dragRef.current.moved && (selectedName || clickable)) {
      const rect = canvasRef.current!.getBoundingClientRect()
      const mx = event.clientX - rect.left
      const my = event.clientY - rect.top
      onPlace((mx - transform.ox) / transform.scale, (my - transform.oy) / transform.scale)
    }
    dragRef.current = null
  }

  return (
    <div>
      <div className="relative">
        <canvas
          ref={canvasRef}
          aria-busy={!ready && !failed}
          className={`aspect-video w-full rounded-lg ${ready ? 'cursor-crosshair' : 'cursor-wait opacity-60'}`}
          onMouseDown={onMouseDown}
          onMouseMove={onMouseMove}
          onMouseUp={onMouseUp}
          onMouseLeave={() => {
            dragRef.current = null
          }}
        />
        {!ready && !failed && (
          <span
            role="status"
            className="pointer-events-none absolute top-2 left-2 rounded-md bg-card px-2 py-1 text-xs"
          >
            {t('calibration.frameLoading')}
          </span>
        )}
      </div>
      {failed && (
        <ErrorState
          error={new Error(t('calibration.frameFailed'))}
          onRetry={() => {
            setFailedSrc(null)
            setAttempt((n) => n + 1)
          }}
        />
      )}
    </div>
  )
}
