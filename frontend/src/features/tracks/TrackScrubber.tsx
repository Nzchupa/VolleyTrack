import { useTranslation } from 'react-i18next'

import type { TrackInfo } from '@/lib/api'

interface TrackScrubberProps {
  frame: number
  lastFrame: number
  track: TrackInfo | undefined
  onChange: (frame: number) => void
}

/** Slider through the whole video, with the part where the selected track is seen marked. */
export function TrackScrubber({ frame, lastFrame, track, onChange }: TrackScrubberProps) {
  const { t } = useTranslation()
  const percent = (value: number) => `${(value / Math.max(1, lastFrame)) * 100}%`
  return (
    <div>
      <div className="relative h-2 rounded-full bg-muted">
        {track && (
          <div
            className="absolute h-full min-w-1 rounded-full bg-primary"
            style={{
              left: percent(track.frame_from),
              width: percent(track.frame_to - track.frame_from),
            }}
          />
        )}
      </div>
      <input
        type="range"
        className="w-full accent-primary"
        aria-label={t('player.time')}
        min={0}
        max={lastFrame}
        value={Math.min(frame, lastFrame)}
        onChange={(event) => onChange(Number(event.target.value))}
      />
    </div>
  )
}
