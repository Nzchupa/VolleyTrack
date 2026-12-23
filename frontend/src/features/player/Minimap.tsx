import { useEffect, useMemo, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { notReady, positionsApi, teamsApi, tracksApi, type TrackDisplay } from '@/lib/api'
import { COURT_LINES, courtToCanvas } from '@/lib/court'

import { frameAt, HOLD_FRAMES } from './overlayFrames'
import { PREFETCH_LEAD_S, WINDOW_S, WINDOW_STALE_MS } from './windows'

interface MinimapProps {
  videoId: string
  fps: number
  currentTime: number
  allPeople?: boolean
}

interface Dot {
  trackId: string
  x: number
  y: number
  r: number
}

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

/** Relative luminance (0–1) of a #rrggbb colour; 0.5 for anything else. */
function luminance(color: string): number {
  const match = /^#([0-9a-f]{6})$/i.exec(color)
  if (!match) {
    return 0.5
  }
  const value = parseInt(match[1], 16)
  const [r, g, b] = [(value >> 16) & 255, (value >> 8) & 255, value & 255].map((c) => {
    const s = c / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** Text colour readable on ``fill``: the darker or lighter of the theme's text/background. */
function readableOn(fill: string): string {
  const text = cssVar('--text')
  const bg = cssVar('--bg')
  const [dark, light] = luminance(text) < luminance(bg) ? [text, bg] : [bg, text]
  return luminance(fill) > 0.35 ? dark : light
}

export function Minimap({ videoId, fps, currentTime, allPeople = false }: MinimapProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const dotsRef = useRef<Dot[]>([])
  const [picked, setPicked] = useState<string | null>(null)
  const [teamId, setTeamId] = useState('')
  const [number, setNumber] = useState('')
  const [substitution, setSubstitution] = useState(false)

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
  const pickedInfo = picked ? tracks[picked] : undefined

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

    const frameIdx = frameAt(currentTime, fps)
    let rows: [string, number, number][] | undefined
    for (let back = 0; back <= HOLD_FRAMES && !rows; back += 1) {
      rows = frames.get(frameIdx - back)
    }
    const dots: Dot[] = []
    const accent = cssVar('--accent')
    const { scale } = courtToCanvas(0, 0, width, height)
    // Big enough for a two-digit number and a finger tap on a phone.
    // DE: Groß genug für eine zweistellige Nummer und einen Fingertipp.
    const r = Math.max(9, scale * 0.6)
    for (const [trackId, x_m, y_m] of rows ?? []) {
      const { x, y } = courtToCanvas(x_m, y_m, width, height)
      const info = tracks[trackId]
      // Team colours are the owner's data (team library), not UI styling.
      // DE: Teamfarben sind Nutzerdaten (Teambibliothek), kein UI-Styling.
      const fill = (info?.team_id && teamColor.get(info.team_id)) || accent
      ctx.fillStyle = fill
      ctx.beginPath()
      ctx.arc(x, y, r, 0, Math.PI * 2)
      ctx.fill()
      ctx.lineWidth = trackId === picked ? 3 : 1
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
  }, [frames, tracks, teamColor, currentTime, fps, picked])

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
    if (!best) {
      setPicked(null)
      return
    }
    const info = tracks[best.trackId]
    setPicked(best.trackId)
    setTeamId(info?.team_id ?? teams.data?.find((team) => team.is_mine)?.id ?? '')
    setNumber(info?.number != null ? String(info.number) : '')
    setSubstitution(false)
  }

  const assign = useMutation({
    mutationFn: async () => {
      const info = pickedInfo
      if (!info) {
        throw new Error('no track')
      }
      if (info.identity) {
        const fromFrame = substitution ? frameAt(currentTime, fps) : undefined
        return tracksApi.assignSlot(videoId, info.identity, teamId, Number(number), fromFrame)
      }
      // Not stitched yet (old processing): assign the single track.
      // DE: Noch nicht verbunden (alte Verarbeitung): nur den einen Track zuordnen.
      await tracksApi.assign(videoId, info.track_no!, teamId, Number(number))
      return { op: 'assign', track_nos: [info.track_no!] }
    },
    onSuccess: (result) => {
      toast.success(t('player.assigned', { count: result.track_nos.length }))
      for (const key of ['positions', 'overlay', 'tracks']) {
        void queryClient.invalidateQueries({ queryKey: [key, videoId] })
      }
      setPicked(null)
    },
    onError: (error) => toast.error(error.message),
  })

  const canAssign =
    pickedInfo != null &&
    (pickedInfo.identity != null || pickedInfo.track_no != null) &&
    teamId !== '' &&
    Number(number) > 0

  return (
    <div className="space-y-2">
      <canvas
        ref={canvasRef}
        onClick={onCanvasClick}
        className="aspect-[9/18] w-full cursor-pointer rounded-lg border border-border"
      />
      {positions.isError && !notReady(positions.error) && (
        <ErrorState error={positions.error} onRetry={() => void positions.refetch()} />
      )}
      {pickedInfo && (
        <div className="space-y-2 rounded-lg border border-border bg-card p-3">
          <div className="font-medium">{t('player.assignTitle', { label: pickedInfo.label })}</div>
          <p className="text-xs text-muted-foreground">{t('player.assignHint')}</p>
          {(teams.data?.length ?? 0) === 0 ? (
            <p className="text-sm">{t('player.noTeams')}</p>
          ) : (
            <>
              <Select value={teamId} onChange={(event) => setTeamId(event.target.value)}>
                <option value="">{t('editor.team')}</option>
                {teams.data?.map((team) => (
                  <option key={team.id} value={team.id}>
                    {team.name}
                  </option>
                ))}
              </Select>
              <Input
                type="number"
                min={1}
                inputMode="numeric"
                placeholder={t('editor.number')}
                value={number}
                onChange={(event) => setNumber(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' && canAssign) {
                    assign.mutate()
                  }
                }}
              />
              {pickedInfo.identity && (
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={substitution}
                    onChange={(event) => setSubstitution(event.target.checked)}
                  />
                  {t('player.substitution')}
                </label>
              )}
              <Button
                className="w-full"
                disabled={!canAssign || assign.isPending}
                onClick={() => assign.mutate()}
              >
                {t('editor.assign')}
              </Button>
            </>
          )}
        </div>
      )}
    </div>
  )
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
