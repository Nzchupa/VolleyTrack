import { useRef, useState } from 'react'

import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { useRallyUpdate } from '@/features/score/useRallyUpdate'
import type { Rally } from '@/lib/api'
import { formatClock, formatNumber } from '@/lib/format'

import { frameAt } from './overlayFrames'

// The strip shows this much before and after the rally: on the whole bar of a long video
// a rally is only a few pixels wide.
// DE: So viel zeigt der Streifen vor und nach dem Ballwechsel: auf dem ganzen Balken eines
// langen Videos ist er nur wenige Pixel breit.
const AROUND_S = 10
const MIN_RALLY_S = 0.5
const KEY_STEP_S = 0.1
const SEEK_EVERY_MS = 120

type Edge = 'start' | 'end'

interface RallyBoundsProps {
  rally: Rally
  /** End of the rally before and start of the one after: the borders stay between them. */
  min: number
  max: number
  fps: number
  currentTime: number
  onSeek: (time: number) => void
}

/** Strip around one rally whose two borders can be dragged or set to the playhead. */
export function RallyBounds({ rally, min, max, fps, currentTime, onSeek }: RallyBoundsProps) {
  const { t } = useTranslation()
  const update = useRallyUpdate()
  const stripRef = useRef<HTMLDivElement>(null)
  const lastSeek = useRef(0)
  const [draft, setDraft] = useState<{ edge: Edge; frame: number } | null>(null)

  const saved = { start: rally.frame_start, end: rally.frame_end }
  const shown = draft ? { ...saved, [draft.edge]: draft.frame } : saved
  const from = Math.max(0, saved.start - AROUND_S * fps)
  const to = saved.end + AROUND_S * fps
  const at = (frame: number) => `${(100 * Math.max(0, Math.min(to - from, frame - from))) / (to - from)}%`

  const shortest = Math.round(MIN_RALLY_S * fps)
  const limits = {
    start: [Math.max(min, Math.ceil(from)), saved.end - shortest],
    end: [saved.start + shortest, Math.min(max, Math.floor(to))],
  } as const
  const clamp = (edge: Edge, frame: number) =>
    Math.max(limits[edge][0], Math.min(limits[edge][1], Math.round(frame)))

  function save(edge: Edge, frame: number) {
    if (frame === saved[edge]) {
      setDraft(null)
      return
    }
    setDraft({ edge, frame })
    update.mutate(
      { id: rally.id, data: edge === 'start' ? { frame_start: frame } : { frame_end: frame } },
      { onSettled: () => setDraft(null) },
    )
  }

  function drag(edge: Edge, event: React.PointerEvent) {
    const rect = stripRef.current?.getBoundingClientRect()
    if (!rect || rect.width === 0) {
      return
    }
    const frame = clamp(edge, from + ((event.clientX - rect.left) / rect.width) * (to - from))
    setDraft({ edge, frame })
    // The picture follows the border, but not faster than the video can seek.
    // DE: Das Bild folgt der Grenze, aber nicht schneller, als das Video springen kann.
    if (event.timeStamp - lastSeek.current > SEEK_EVERY_MS) {
      lastSeek.current = event.timeStamp
      onSeek((frame + 0.5) / fps)
    }
  }

  function onKeyDown(edge: Edge, event: React.KeyboardEvent) {
    const direction = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[event.key]
    if (!direction) {
      return
    }
    // The player uses the arrow keys too (DE: der Player nutzt die Pfeiltasten auch).
    event.preventDefault()
    event.stopPropagation()
    const step = Math.max(1, Math.round((event.shiftKey ? 1 : KEY_STEP_S) * fps))
    const frame = clamp(edge, shown[edge] + direction * step)
    setDraft({ edge, frame })
    onSeek((frame + 0.5) / fps)
  }

  function release(edge: Edge) {
    if (draft?.edge === edge) {
      onSeek((draft.frame + 0.5) / fps)
      save(edge, draft.frame)
    }
  }

  const playhead = frameAt(currentTime, fps)
  // 0:09,9 with the tenth cut off like the seconds, never rounded up to 0:09,10.
  // DE: Zehntel abgeschnitten wie die Sekunden, nie aufgerundet.
  const exact = (frame: number) =>
    `${formatClock(frame / fps)}${formatNumber((Math.floor((frame / fps) * 10) % 10) / 10, 1).slice(1)}`

  const handle = (edge: Edge) => (
    <div
      role="slider"
      tabIndex={update.isPending ? -1 : 0}
      aria-label={t(`timeline.${edge}`)}
      aria-valuemin={limits[edge][0]}
      aria-valuemax={limits[edge][1]}
      aria-valuenow={shown[edge]}
      aria-valuetext={exact(shown[edge])}
      className="absolute top-0 flex h-full w-11 -translate-x-1/2 cursor-ew-resize touch-none justify-center rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:w-6"
      style={{ left: at(shown[edge]) }}
      onPointerDown={(event) => {
        if (!update.isPending) {
          event.currentTarget.setPointerCapture?.(event.pointerId)
          drag(edge, event)
        }
      }}
      onPointerMove={(event) => draft?.edge === edge && !update.isPending && drag(edge, event)}
      onPointerUp={() => release(edge)}
      onPointerCancel={() => setDraft(null)}
      onKeyDown={(event) => !update.isPending && onKeyDown(edge, event)}
      onKeyUp={() => !update.isPending && release(edge)}
      onBlur={() => !update.isPending && release(edge)}
    >
      <span className="h-full w-1.5 rounded bg-foreground" />
    </div>
  )

  return (
    <div className="mt-2 space-y-2">
      <div ref={stripRef} className="relative mx-6 h-11 rounded-md bg-muted lg:h-8">
        <div
          className="absolute top-0 h-full bg-primary opacity-60"
          style={{ left: at(shown.start), right: `calc(100% - ${at(shown.end)})` }}
        />
        {playhead >= from && playhead <= to && (
          <div
            className="pointer-events-none absolute top-0 h-full w-0.5 bg-accent-text"
            style={{ left: at(playhead) }}
          />
        )}
        {handle('start')}
        {handle('end')}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Button
          size="sm"
          variant="outline"
          disabled={update.isPending || clamp('start', playhead) !== playhead}
          onClick={() => save('start', playhead)}
        >
          {t('timeline.startHere')}
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={update.isPending || clamp('end', playhead) !== playhead}
          onClick={() => save('end', playhead)}
        >
          {t('timeline.endHere')}
        </Button>
        <span className="tabular-nums text-muted-foreground">
          {exact(shown.start)} – {exact(shown.end)}
        </span>
      </div>
    </div>
  )
}
