import { useEffect, useState } from 'react'

import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import type { TrackInfo } from '@/lib/api'

const PREVIEW_DELAY_MS = 250

interface SplitPanelProps {
  track: TrackInfo
  fps: number
  disabled: boolean
  onSplit: (frameIdx: number) => void
}

// Choose where one track turns into another person: the player just before and just after
// the cut are shown side by side. Mount with the track as `key`.
// DE: Wählen, wo ein Track zu einer anderen Person wird; der Spieler direkt vor und nach
// dem Schnitt steht nebeneinander. Mit dem Track als `key` einbinden.
export function SplitPanel({ track, fps, disabled, onSplit }: SplitPanelProps) {
  const { t } = useTranslation()
  const [cut, setCut] = useState(Math.round((track.frame_from + track.frame_to + 1) / 2))
  // The pictures follow once the slider rests: each one is cut out of the video.
  // DE: Die Bilder folgen, wenn der Regler ruht: jedes wird aus dem Video geschnitten.
  const [shown, setShown] = useState(cut)
  useEffect(() => {
    const timer = window.setTimeout(() => setShown(cut), PREVIEW_DELAY_MS)
    return () => window.clearTimeout(timer)
  }, [cut])

  return (
    <div className="space-y-2">
      <Label htmlFor="split-at">{t('editor.splitAt', { time: (cut / fps).toFixed(1) })}</Label>
      <input
        id="split-at"
        type="range"
        className="w-full accent-primary"
        min={track.frame_from + 1}
        max={track.frame_to}
        value={cut}
        onChange={(event) => setCut(Number(event.target.value))}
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
        disabled={disabled}
        onClick={() => onSplit(cut)}
      >
        {t('editor.split')}
      </Button>
    </div>
  )
}
