import { useEffect, useState } from 'react'

import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import type { TrackInfo } from '@/lib/api'
import { formatNumber } from '@/lib/format'

const PREVIEW_DELAY_MS = 250

interface SplitPanelProps {
  track: TrackInfo
  fps: number
  disabled: boolean
  /** Frame on screen; the second part starts with it. */
  frame: number
  onFrameChange: (frame: number) => void
  onSplit: (frameIdx: number) => void
}

// Cut one track where it turns into another person: at the frame the video shows. The player
// just before and just after the cut are shown side by side.
// DE: Einen Track dort schneiden, wo er zu einer anderen Person wird: beim gezeigten Frame.
// Der Spieler direkt vor und nach dem Schnitt steht nebeneinander.
export function SplitPanel({
  track,
  fps,
  disabled,
  frame,
  onFrameChange,
  onSplit,
}: SplitPanelProps) {
  const { t } = useTranslation()
  const inside = frame > track.frame_from && frame <= track.frame_to
  const cut = Math.min(track.frame_to, Math.max(track.frame_from + 1, frame))
  // The pictures follow once the video rests: each one is cut out of the video.
  // DE: Die Bilder folgen, wenn das Video ruht: jedes wird aus dem Video geschnitten.
  const [shown, setShown] = useState(cut)
  useEffect(() => {
    const timer = window.setTimeout(() => setShown(cut), PREVIEW_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [cut])

  return (
    <div className="space-y-2">
      <Label htmlFor="split-at">{t('editor.splitAt', { time: formatNumber(cut / fps, 1) })}</Label>
      <input
        id="split-at"
        type="range"
        className="w-full accent-primary"
        min={track.frame_from + 1}
        max={track.frame_to}
        value={cut}
        onChange={(event) => onFrameChange(Number(event.target.value))}
      />
      <div className="grid grid-cols-2 gap-2">
        {(['before', 'after'] as const).map((side) => (
          <figure key={side} className="space-y-1 text-center text-xs text-muted-foreground">
            <img
              src={`/api/tracks/${track.id}/thumb?frame_idx=${side === 'before' ? shown - 1 : shown}`}
              alt=""
              className="h-28 w-full rounded bg-muted object-contain"
            />
            <figcaption>{t(`editor.split_${side}`)}</figcaption>
          </figure>
        ))}
      </div>
      <Button
        variant="outline"
        className="w-full"
        disabled={disabled || !inside}
        onClick={() => onSplit(cut)}
      >
        {t('editor.split')}
      </Button>
      {!inside && <p className="text-xs text-muted-foreground">{t('editor.splitOutside')}</p>}
    </div>
  )
}
