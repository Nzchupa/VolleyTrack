import { useEffect, useMemo, useRef, useState } from 'react'

import { useQuery, useQueryClient } from '@tanstack/react-query'

import { useTheme } from '@/app/theme'
import { ErrorState } from '@/components/ErrorState'
import { notReady, positionsApi, teamsApi, type TrackDisplay } from '@/lib/api'
import { cssVar, drawFloor, drawLines, readableOn } from '@/lib/canvas'
import { minimapToCanvas } from '@/lib/court'

import { AssignForm, type PickedTrack } from './AssignForm'
import { frameAt, HOLD_FRAMES } from './overlayFrames'
import { PREFETCH_LEAD_S, WINDOW_S, WINDOW_STALE_MS } from './windows'

interface MinimapProps {
  videoId: string
  fps: number
  currentTime: number
  allPeople?: boolean
  /** Shared selection; without it the map keeps its own and shows the number form itself. */
  picked?: PickedTrack | null
  onPick?: (picked: PickedTrack | null) => void
}

interface Dot {
  trackId: string
  x: number
  y: number
  r: number
}

export function Minimap({
  videoId,
  fps,
  currentTime,
  allPeople = false,
  picked: sharedPick,
  onPick,
}: MinimapProps) {
  const queryClient = useQueryClient()
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const { resolvedTheme } = useTheme()
  const dotsRef = useRef<Dot[]>([])
  const [ownPicked, setOwnPicked] = useState<PickedTrack | null>(null)
  const picked = onPick ? (sharedPick ?? null) : ownPicked
  const pickedId = picked?.id

  const windowStart = Math.floor(currentTime / WINDOW_S) * WINDOW_S
  const positionsQuery = (start: number) => ({
    queryKey: ['positions', videoId, start, allPeople],
    queryFn: () => positionsApi.get(videoId, start, start + WINDOW_S, allPeople),
    staleTime: WINDOW_STALE_MS,
  })
  const positions = useQuery(positionsQuery(windowStart))
  useEffect(() => {
    if (currentTime > windowStart + WINDOW_S - PREFETCH_LEAD_S) {
      void queryClient.prefetchQuery(positionsQuery(windowStart + WINDOW_S))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentTime, windowStart, videoId, allPeople])
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

  const frames = useMemo(() => new Map(positions.data?.frames ?? []), [positions.data])
  const tracks = useMemo<Record<string, TrackDisplay>>(
    () => positions.data?.tracks ?? {},
    [positions.data],
  )
  const teamColor = useMemo(
    () => new Map((teams.data ?? []).map((team) => [team.id, team.color_primary])),
    [teams.data],
  )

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

    drawFloor(ctx, width, height, minimapToCanvas)
    drawLines(ctx, width, height, minimapToCanvas)

    const frameIdx = frameAt(currentTime, fps)
    let rows: [string, number, number][] | undefined
    for (let back = 0; back <= HOLD_FRAMES && !rows; back += 1) {
      rows = frames.get(frameIdx - back)
    }
    const dots: Dot[] = []
    const accent = cssVar('--accent')
    const { scale } = minimapToCanvas(0, 0, width, height)
    // Big enough for a two-digit number and a finger tap on a phone.
    // DE: Groß genug für eine zweistellige Nummer und einen Fingertipp.
    const r = Math.max(9, scale * 0.6)
    for (const [trackId, x_m, y_m] of rows ?? []) {
      const point = minimapToCanvas(x_m, y_m, width, height)
      // A player further out (a server with a long run-up) waits at the edge, not cut off.
      // DE: Wer weiter draußen steht (langer Anlauf), bleibt am Rand sichtbar.
      const x = Math.min(width - r - 1, Math.max(r + 1, point.x))
      const y = Math.min(height - r - 1, Math.max(r + 1, point.y))
      const info = tracks[trackId]
      // Team colours are the owner's data (team library), not UI styling.
      // DE: Teamfarben sind Nutzerdaten (Teambibliothek), kein UI-Styling.
      const fill = (info?.team_id && teamColor.get(info.team_id)) || accent
      ctx.fillStyle = fill
      ctx.beginPath()
      ctx.arc(x, y, r, 0, Math.PI * 2)
      ctx.fill()
      ctx.lineWidth = trackId === pickedId ? 3 : 1
      ctx.strokeStyle = cssVar('--court-line')
      ctx.stroke()
      ctx.fillStyle = readableOn(fill)
      ctx.font = `bold ${Math.round(r * 0.95)}px system-ui, sans-serif`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(info?.label ?? '', x, y + 0.5)
      dots.push({ trackId, x, y, r })
    }
    dotsRef.current = dots
  }, [frames, tracks, teamColor, currentTime, fps, pickedId, resolvedTheme])

  function onCanvasClick(event: React.MouseEvent<HTMLCanvasElement>) {
    const rect = event.currentTarget.getBoundingClientRect()
    const px = event.clientX - rect.left
    const py = event.clientY - rect.top
    let best: Dot | null = null
    let bestDist = Infinity
    for (const dot of dotsRef.current) {
      const dist = Math.hypot(dot.x - px, dot.y - py)
      if (dist <= dot.r * 1.6 && dist < bestDist) {
        best = dot
        bestDist = dist
      }
    }
    const info = best && tracks[best.trackId]
    ;(onPick ?? setOwnPicked)(best && info ? { id: best.trackId, info } : null)
  }

  return (
    <div className="space-y-2">
      <canvas
        ref={canvasRef}
        onClick={onCanvasClick}
        className="aspect-[13/24] w-full cursor-pointer rounded-lg border border-border"
      />
      {positions.isError && !notReady(positions.error) && (
        <ErrorState error={positions.error} onRetry={() => void positions.refetch()} />
      )}
      {!onPick && picked && (
        <AssignForm
          key={picked.id}
          videoId={videoId}
          fps={fps}
          currentTime={currentTime}
          info={picked.info}
          onDone={() => setOwnPicked(null)}
        />
      )}
    </div>
  )
}
