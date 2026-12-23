import { useEffect, useRef, useState } from 'react'

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Pause, Play, StepBack, StepForward } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { overlayApi, type TrackDisplay } from '@/lib/api'

import {
  ballTrail,
  boxesAt,
  frameAt,
  indexBall,
  indexOverlay,
  skeletonSegments,
  type BallIndex,
  type OverlayIndex,
} from './overlayFrames'
import { PREFETCH_LEAD_S, WINDOW_S, WINDOW_STALE_MS } from './windows'

// Frames of ball trail drawn behind the ball (~0.3 s at 30 fps).
// DE: Frames der Ballspur hinter dem Ball (~0,3 s bei 30 fps).
const BALL_TRAIL_FRAMES = 10

// requestVideoFrameCallback is missing from older TS DOM typings and some browsers.
// DE: requestVideoFrameCallback fehlt in älteren TS-Typen und manchen Browsern.
type FrameCallbackVideo = HTMLVideoElement & {
  requestVideoFrameCallback?: (cb: (now: number, meta: { mediaTime: number }) => void) => number
  cancelVideoFrameCallback?: (handle: number) => void
}

interface VideoPlayerProps {
  videoId: string
  fps: number
  onTimeChange: (time: number) => void
  seekTo?: { t: number; n: number } | null
  /** Also draw people judged off the court (bench, spectators, referee). */
  allPeople?: boolean
  onAllPeopleChange?: (value: boolean) => void
}

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

export function VideoPlayer({
  videoId,
  fps,
  onTimeChange,
  seekTo,
  allPeople = false,
  onAllPeopleChange,
}: VideoPlayerProps) {
  const { t } = useTranslation()
  const videoRef = useRef<HTMLVideoElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState(1)
  const [showBoxes, setShowBoxes] = useState(true)
  const [showIds, setShowIds] = useState(true)
  const [showBall, setShowBall] = useState(true)
  const [showSkeletons, setShowSkeletons] = useState(false)
  const [currentTime, setCurrentTime] = useState(0)

  const queryClient = useQueryClient()
  const windowStart = Math.floor(currentTime / WINDOW_S) * WINDOW_S
  // Keypoints make the response several times larger, so they are only fetched when
  // skeletons are switched on.
  // DE: Punkte vergrößern die Antwort stark, daher nur bei eingeschalteten Skeletten laden.
  const overlayQuery = (start: number) => ({
    queryKey: ['overlay', videoId, start, showSkeletons, allPeople],
    queryFn: () => overlayApi.get(videoId, start, start + WINDOW_S, showSkeletons, allPeople),
    staleTime: WINDOW_STALE_MS,
  })
  const overlay = useQuery(overlayQuery(windowStart))

  // The draw loop runs outside React renders, so it reads the latest state from a ref.
  // DE: Die Zeichenschleife läuft außerhalb von React-Renders und liest den Zustand aus einem Ref.
  const indexRef = useRef<OverlayIndex>(new Map())
  const tracksRef = useRef<Record<string, TrackDisplay>>({})
  const ballRef = useRef<BallIndex>(new Map())
  const optionsRef = useRef({ showBoxes, showIds, showSkeletons, showBall, fps })
  useEffect(() => {
    indexRef.current = indexOverlay(overlay.data)
    tracksRef.current = overlay.data?.tracks ?? {}
    ballRef.current = indexBall(overlay.data)
    optionsRef.current = { showBoxes, showIds, showSkeletons, showBall, fps }
    drawOverlay(videoRef.current?.currentTime ?? 0)
  }, [overlay.data, fps, showBoxes, showIds, showSkeletons, showBall])

  // Prefetch the next window so boxes do not vanish while it loads at the boundary.
  // DE: Nächstes Fenster vorladen, damit Boxen an der Grenze nicht verschwinden.
  useEffect(() => {
    if (currentTime > windowStart + WINDOW_S - PREFETCH_LEAD_S) {
      void queryClient.prefetchQuery(overlayQuery(windowStart + WINDOW_S))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentTime, windowStart, videoId])

  useEffect(() => {
    const video = videoRef.current as FrameCallbackVideo | null
    if (!video) {
      return
    }
    const onTime = () => {
      const time = video.currentTime
      setCurrentTime(time)
      onTimeChange(time)
    }
    // Redraw on every presented video frame. `timeupdate` fires only ~4× per second,
    // which made boxes jump and trail behind the players.
    // DE: Bei jedem angezeigten Videoframe neu zeichnen; `timeupdate` kommt nur ~4×/s,
    // dadurch sprangen die Boxen und hingen den Spielern hinterher.
    let handle = 0
    let stopped = false
    const useFrameCallback = typeof video.requestVideoFrameCallback === 'function'
    const loop = () => {
      if (stopped) {
        return
      }
      if (useFrameCallback) {
        handle = video.requestVideoFrameCallback!((_now, meta) => {
          drawOverlay(meta.mediaTime)
          loop()
        })
      } else {
        handle = requestAnimationFrame(() => {
          drawOverlay(video.currentTime)
          loop()
        })
      }
    }
    const redraw = () => drawOverlay(video.currentTime)
    loop()
    video.addEventListener('timeupdate', onTime)
    video.addEventListener('seeked', redraw)
    video.addEventListener('loadeddata', redraw)
    window.addEventListener('resize', redraw)
    return () => {
      stopped = true
      if (useFrameCallback) {
        video.cancelVideoFrameCallback?.(handle)
      } else {
        cancelAnimationFrame(handle)
      }
      video.removeEventListener('timeupdate', onTime)
      video.removeEventListener('seeked', redraw)
      video.removeEventListener('loadeddata', redraw)
      window.removeEventListener('resize', redraw)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [videoId])

  useEffect(() => {
    if (seekTo && videoRef.current) {
      videoRef.current.currentTime = seekTo.t
    }
  }, [seekTo])

  function drawOverlay(time: number) {
    const canvas = canvasRef.current
    const video = videoRef.current
    if (!canvas || !video) {
      return
    }
    const { showBoxes, showIds, showSkeletons, showBall, fps } = optionsRef.current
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

    const frame = frameAt(time, fps)
    const boxes = showBoxes || showSkeletons ? boxesAt(indexRef.current, frame) : []
    const trail = showBall ? ballTrail(ballRef.current, frame, BALL_TRAIL_FRAMES) : []
    if (boxes.length === 0 && trail.length === 0) {
      return
    }
    const vw = video.videoWidth || 1
    const vh = video.videoHeight || 1
    // The video is letterboxed (object-fit: contain) inside the 16:9 box; map boxes into
    // the drawn picture, not the whole canvas, or non-16:9 videos get shifted boxes.
    // DE: Das Video ist eingepasst (contain); Boxen ins sichtbare Bild abbilden.
    const scale = Math.min(width / vw, height / vh)
    const ox = (width - vw * scale) / 2
    const oy = (height - vh * scale) / 2
    const accent = cssVar('--accent')

    for (const [trackId, x1, y1, x2, y2, interpolated, keypoints] of boxes) {
      ctx.strokeStyle = accent
      ctx.lineWidth = 2
      // Dashed = filled in between detections, not seen by the detector on this frame.
      // DE: Gestrichelt = zwischen Erkennungen ergänzt, in diesem Frame nicht erkannt.
      ctx.setLineDash(interpolated ? [6, 4] : [])
      // 2 = estimated: the player is hidden, the last seen pose is moved along the
      // estimated path; drawn faint so it is not taken for a detection.
      // DE: 2 = geschätzt: Spieler verdeckt, letzte Pose entlang des geschätzten Wegs.
      ctx.globalAlpha = interpolated === 2 ? 0.45 : 1
      if (showBoxes) {
        ctx.strokeRect(ox + x1 * scale, oy + y1 * scale, (x2 - x1) * scale, (y2 - y1) * scale)
      }
      if (showSkeletons) {
        ctx.beginPath()
        for (const [ax, ay, bx, by] of skeletonSegments(keypoints)) {
          ctx.moveTo(ox + ax * scale, oy + ay * scale)
          ctx.lineTo(ox + bx * scale, oy + by * scale)
        }
        ctx.stroke()
      }
      if (showIds) {
        // Jersey number if assigned, else the stable slot (A3), never the raw tracker id.
        // DE: Rückennummer, sonst der stabile Slot (A3), nie die rohe Tracker-ID.
        const label = tracksRef.current[trackId]?.label ?? `#${trackId}`
        ctx.fillStyle = accent
        ctx.font = 'bold 13px system-ui, sans-serif'
        ctx.setLineDash([])
        ctx.fillText(label, ox + x1 * scale, oy + y1 * scale - 4)
      }
      ctx.globalAlpha = 1
    }

    if (trail.length > 0) {
      const ball = cssVar('--ball')
      ctx.setLineDash([])
      ctx.strokeStyle = ball
      ctx.lineWidth = 2
      // Fading trail: older segments are more transparent.
      // DE: Verblassende Spur: ältere Abschnitte sind transparenter.
      for (let i = 1; i < trail.length; i += 1) {
        ctx.globalAlpha = i / trail.length
        ctx.beginPath()
        ctx.moveTo(ox + trail[i - 1][0] * scale, oy + trail[i - 1][1] * scale)
        ctx.lineTo(ox + trail[i][0] * scale, oy + trail[i][1] * scale)
        ctx.stroke()
      }
      ctx.globalAlpha = 1
      const [bx, by, interpolated] = trail[trail.length - 1]
      ctx.beginPath()
      ctx.arc(ox + bx * scale, oy + by * scale, 7, 0, 2 * Math.PI)
      // Hollow = interpolated between detections, filled = seen on this frame.
      // DE: Hohl = zwischen Erkennungen interpoliert, gefüllt = in diesem Frame erkannt.
      if (interpolated) {
        ctx.stroke()
      } else {
        ctx.fillStyle = ball
        ctx.fill()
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
    } else {
      video.pause()
    }
  }

  function step(direction: -1 | 1) {
    const video = videoRef.current
    if (!video) {
      return
    }
    video.pause()
    // Seek to the middle of the target frame so the browser cannot land on its neighbour.
    // DE: In die Mitte des Zielframes springen, damit der Browser nicht beim Nachbarn landet.
    const frame = Math.max(0, frameAt(video.currentTime, fps) + direction)
    video.currentTime = (frame + 0.5) / fps
  }

  return (
    <div>
      <div className="relative aspect-video overflow-hidden rounded-lg bg-black">
        <video
          ref={videoRef}
          src={`/api/videos/${videoId}/stream`}
          className="h-full w-full"
          onClick={togglePlay}
          // The video itself says whether it plays: it also stops at its end or by a media key.
          // DE: Das Video meldet selbst, ob es läuft: es stoppt auch am Ende oder per Medientaste.
          onPlay={() => setPlaying(true)}
          onPause={() => setPlaying(false)}
          onEnded={() => setPlaying(false)}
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
          <input
            type="checkbox"
            checked={showSkeletons}
            onChange={(event) => setShowSkeletons(event.target.checked)}
          />
          {t('player.skeletons')}
        </label>
        <label className="flex items-center gap-1 text-sm">
          <input type="checkbox" checked={showIds} onChange={(event) => setShowIds(event.target.checked)} />
          {t('player.ids')}
        </label>
        <label className="flex items-center gap-1 text-sm">
          <input type="checkbox" checked={showBall} onChange={(event) => setShowBall(event.target.checked)} />
          {t('player.ball')}
        </label>
        {onAllPeopleChange && (
          <label className="flex items-center gap-1 text-sm" title={t('player.allPeopleHint')}>
            <input
              type="checkbox"
              checked={allPeople}
              onChange={(event) => onAllPeopleChange(event.target.checked)}
            />
            {t('player.allPeople')}
          </label>
        )}
      </div>
    </div>
  )
}
