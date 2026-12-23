import { useEffect, useImperativeHandle, useMemo, useRef, useState, type Ref } from 'react'

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Pause, Play, SkipBack, SkipForward, StepBack, StepForward } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { overlayApi, teamsApi, type Rally, type TrackDisplay } from '@/lib/api'
import { cssVar, readableOn } from '@/lib/canvas'
import { durationText, formatClock } from '@/lib/format'

import type { PickedTrack } from './AssignForm'
import { notForPlayer } from './keys'
import {
  ballTrail,
  boxAt,
  boxesAt,
  frameAt,
  indexBall,
  indexOverlay,
  skeletonSegments,
  type BallIndex,
  type OverlayIndex,
} from './overlayFrames'
import { playSpans, skipFrom, spansLength } from './rallySpans'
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
  /** Track drawn as selected. */
  selectedId?: string | null
  /**
   * A click on a box picks the player and stops the video, elsewhere null; without it a click
   * only plays. ``true`` for a click beside the players means it must not play either.
   */
  onPick?: (picked: PickedTrack | null, wasPlaying: boolean) => boolean | void
  /** For the "previous/next rally" buttons and "rallies only". */
  rallies?: Rally[]
  /** Time where the video came to rest: paused, or moved while paused. */
  onSettle?: (time: number) => void
  controls?: Ref<PlayerControls>
}

/** What others may ask of the player; its real time runs ahead of the reported one. */
export interface PlayerControls {
  time: () => number
  playing: () => boolean
  play: () => void
  pause: () => void
}

const RALLIES_ONLY_KEY = 'volleytrack.ralliesOnly'

// Reach of a tap around a box, in CSS pixels: far players are only ~15 px wide.
// DE: Reichweite eines Tipps um eine Box in CSS-Pixeln; entfernte Spieler sind nur ~15 px breit.
const TAP_REACH_PX = 6
const JUMP_S = 5

/**
 * Where the picture lies in the player. The video is letterboxed (object-fit: contain)
 * inside the 16:9 box, so boxes map into the drawn picture, not into the whole canvas.
 * DE: Lage des Bildes im Player. Das Video ist eingepasst (contain), Boxen gehören daher ins
 * sichtbare Bild, nicht in die ganze Fläche.
 */
function pictureIn(video: HTMLVideoElement, width: number, height: number) {
  const vw = video.videoWidth || 1
  const vh = video.videoHeight || 1
  const scale = Math.min(width / vw, height / vh)
  return { scale, ox: (width - vw * scale) / 2, oy: (height - vh * scale) / 2 }
}

export function VideoPlayer({
  videoId,
  fps,
  onTimeChange,
  seekTo,
  allPeople = false,
  onAllPeopleChange,
  selectedId = null,
  onPick,
  rallies,
  onSettle,
  controls,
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
  const [duration, setDuration] = useState(0)
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

  // Kept in the browser: the second file of a match goes on the same way.
  // DE: Im Browser gemerkt: die zweite Datei eines Spiels läuft genauso weiter.
  const [ralliesOnly, setRalliesOnly] = useState(
    () => window.localStorage.getItem(RALLIES_ONLY_KEY) === 'true',
  )
  const spans = useMemo(() => playSpans(rallies ?? [], fps), [rallies, fps])
  const skipRef = useRef(() => {})
  const inRallyRef = useRef(false)
  skipRef.current = () => {
    const video = videoRef.current
    if (!video || !ralliesOnly || spans.length === 0 || video.paused || video.seeking) {
      return
    }
    const target = skipFrom(spans, video.currentTime)
    if (typeof target === 'number') {
      video.currentTime = target
    } else if (target === 'end' && inRallyRef.current) {
      // Only when the last rally has just ended: who starts the video after it wants to see it.
      // DE: Nur direkt nach dem letzten Ballwechsel; wer danach startet, will es sehen.
      video.pause()
    }
    inRallyRef.current = target !== 'end'
  }
  useImperativeHandle(controls, () => ({
    time: () => videoRef.current?.currentTime ?? 0,
    playing: () => videoRef.current !== null && !videoRef.current.paused,
    play: () => void videoRef.current?.play(),
    pause: () => videoRef.current?.pause(),
  }))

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
  const optionsRef = useRef({ showBoxes, showIds, showSkeletons, showBall, fps, selectedId })
  const teamColorRef = useRef(new Map<string, string>())
  const settleRef = useRef(onSettle)
  settleRef.current = onSettle
  useEffect(() => {
    indexRef.current = indexOverlay(overlay.data)
    tracksRef.current = overlay.data?.tracks ?? {}
    ballRef.current = indexBall(overlay.data)
    optionsRef.current = { showBoxes, showIds, showSkeletons, showBall, fps, selectedId }
    teamColorRef.current = new Map(
      (teams.data ?? []).map((team) => [team.id, team.color_primary]),
    )
    drawOverlay(videoRef.current?.currentTime ?? 0)
  }, [overlay.data, teams.data, fps, selectedId, showBoxes, showIds, showSkeletons, showBall])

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
      skipRef.current()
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
    const onSeeked = () => {
      redraw()
      if (video.paused) {
        settleRef.current?.(video.currentTime)
      }
    }
    loop()
    video.addEventListener('timeupdate', onTime)
    video.addEventListener('seeked', onSeeked)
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
      video.removeEventListener('seeked', onSeeked)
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
    const { showBoxes, showIds, showSkeletons, showBall, fps, selectedId } = optionsRef.current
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
    const { scale, ox, oy } = pictureIn(video, width, height)
    const accent = cssVar('--accent')
    const unknown = cssVar('--box-unknown')

    for (const [trackId, x1, y1, x2, y2, interpolated, keypoints] of boxes) {
      const selected = trackId === selectedId
      const teamId = tracksRef.current[trackId]?.team_id
      // Team colours are the owner's data (team library), not UI styling.
      // DE: Teamfarben sind Nutzerdaten (Teambibliothek), kein UI-Styling.
      const color = selected ? accent : ((teamId && teamColorRef.current.get(teamId)) || unknown)
      ctx.strokeStyle = color
      ctx.lineWidth = selected ? 3 : 2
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
        ctx.font = 'bold 12px system-ui, sans-serif'
        ctx.setLineDash([])
        // On a plate of the team's colour: a dark blue number was lost in the picture.
        // DE: Auf einer Plakette in Teamfarbe; eine dunkelblaue Nummer ging im Bild unter.
        const plate = ctx.measureText(label).width + 6
        const left = ox + x1 * scale
        const top = oy + y1 * scale - 16
        ctx.fillStyle = color
        ctx.fillRect(left - 1, top, plate, 15)
        ctx.fillStyle = selected ? cssVar('--on-accent') : readableOn(color)
        ctx.fillText(label, left + 2, top + 11.5)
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

  function onPictureClick(event: React.MouseEvent<HTMLVideoElement>) {
    const video = event.currentTarget
    if (onPick) {
      const rect = video.getBoundingClientRect()
      const { scale, ox, oy } = pictureIn(video, rect.width, rect.height)
      const x = (event.clientX - rect.left - ox) / scale
      const y = (event.clientY - rect.top - oy) / scale
      const reach = TAP_REACH_PX / scale
      const boxes = showBoxes || showIds ? boxesAt(indexRef.current, frameAt(video.currentTime, fps)) : []
      const hit =
        boxAt(boxes, x, y) ??
        boxAt(
          boxes.map(([id, x1, y1, x2, y2]) => [id, x1 - reach, y1 - reach, x2 + reach, y2 + reach]),
          x,
          y,
        )
      const info = hit && tracksRef.current[hit[0]]
      const wasPlaying = !video.paused
      if (info) {
        video.pause()
        onPick({ id: hit[0], info }, wasPlaying)
        return
      }
      if (onPick(null, wasPlaying)) {
        return
      }
    }
    togglePlay()
  }

  function jump(seconds: number) {
    const video = videoRef.current
    if (video) {
      video.currentTime = Math.max(0, Math.min(video.duration || 0, video.currentTime + seconds))
    }
  }

  // The next start, or the previous one; shortly after a start "previous" means the one before.
  // DE: Der nächste Beginn oder der vorige; kurz nach einem Beginn meint „voriger“ den davor.
  const rallyStarts = (rallies ?? []).map((rally) => rally.frame_start / fps).sort((a, b) => a - b)
  const nextRally = rallyStarts.find((start) => start > currentTime + 0.1)
  const previousRally = rallyStarts.filter((start) => start < currentTime - 1).at(-1)
  function goTo(time: number | undefined) {
    if (time !== undefined && videoRef.current) {
      videoRef.current.currentTime = time
    }
  }

  // No dependencies: the handler must see the current time and rallies.
  // DE: Ohne Abhängigkeiten: der Handler braucht die aktuelle Zeit und Ballwechsel.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (notForPlayer(event)) {
        return
      }
      if (event.code === 'Space') {
        // A focused button or checkbox is pressed by the space bar itself.
        // DE: Fokussierte Knöpfe und Kästchen reagieren selbst auf die Leertaste.
        if (event.target instanceof HTMLElement && event.target.closest('button, a, input, summary')) {
          return
        }
        togglePlay()
      } else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        const direction = event.key === 'ArrowLeft' ? -1 : 1
        if (event.shiftKey) {
          jump(direction * JUMP_S)
        } else {
          step(direction)
        }
      } else {
        return
      }
      event.preventDefault()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  })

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
          playsInline
          onClick={onPictureClick}
          onLoadedMetadata={(event) => setDuration(event.currentTarget.duration)}
          // The video itself says whether it plays: it also stops at its end or by a media key.
          // DE: Das Video meldet selbst, ob es läuft: es stoppt auch am Ende oder per Medientaste.
          onPlay={() => {
            setPlaying(true)
            skipRef.current()
          }}
          onPause={(event) => {
            setPlaying(false)
            onSettle?.(event.currentTarget.currentTime)
          }}
          onEnded={() => setPlaying(false)}
        />
        <canvas ref={canvasRef} className="pointer-events-none absolute inset-0 h-full w-full" />
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-2">
        <Button
          variant="outline"
          size="sm"
          onClick={togglePlay}
          aria-label={t(playing ? 'player.pause' : 'player.play')}
          title={t(playing ? 'player.pause' : 'player.play')}
        >
          {playing ? <Pause size={16} /> : <Play size={16} />}
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => step(-1)}
          aria-label={t('player.frameBack')}
          title={t('player.frameBack')}
        >
          <StepBack size={16} />
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => step(1)}
          aria-label={t('player.frameForward')}
          title={t('player.frameForward')}
        >
          <StepForward size={16} />
        </Button>
        {rallyStarts.length > 0 && (
          <>
            <Button
              variant="outline"
              size="sm"
              onClick={() => goTo(previousRally)}
              disabled={previousRally === undefined}
              aria-label={t('player.previousRally')}
              title={t('player.previousRally')}
            >
              <SkipBack size={16} />
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => goTo(nextRally)}
              disabled={nextRally === undefined}
              aria-label={t('player.nextRally')}
              title={t('player.nextRally')}
            >
              <SkipForward size={16} />
            </Button>
          </>
        )}
        <span className="text-sm tabular-nums">
          {formatClock(currentTime)} / {formatClock(duration)}
        </span>
        <select
          className="h-11 rounded-md lg:h-9 border border-input bg-secondary px-2 text-sm"
          aria-label={t('player.speed')}
          value={speed}
          onChange={(event) => {
            const value = Number(event.target.value)
            setSpeed(value)
            if (videoRef.current) {
              videoRef.current.playbackRate = value
            }
          }}
        >
          <option value={0.5}>0,5×</option>
          <option value={1}>1×</option>
          <option value={2}>2×</option>
        </select>
        {spans.length > 0 && (
          <label className="flex items-center gap-1 text-sm" title={t('player.ralliesOnlyHint')}>
            <input
              type="checkbox"
              checked={ralliesOnly}
              onChange={(event) => {
                setRalliesOnly(event.target.checked)
                window.localStorage.setItem(RALLIES_ONLY_KEY, String(event.target.checked))
              }}
            />
            {t('player.ralliesOnly')}
            {duration > 0 && (
              <span className="text-muted-foreground">
                ({durationText(t, spansLength(spans, duration))})
              </span>
            )}
          </label>
        )}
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
