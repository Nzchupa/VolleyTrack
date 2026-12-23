import { memo } from 'react'

import { Merge } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { TrackInfo } from '@/lib/api'

interface TrackListProps {
  tracks: TrackInfo[]
  fps: number
  selected: number | null
  /** Tracks that could be joined with the selected one. */
  mergeable: Set<number>
  mergeWith: number | null
  onSelect: (track: TrackInfo) => void
  onMergeWith: (trackNo: number) => void
}

// Memoized: a match has hundreds of rows, and the page renders with every time update.
// DE: Gemerkt: ein Spiel hat Hunderte Zeilen, und die Seite rendert bei jedem Zeit-Update.
export const TrackList = memo(function TrackList({
  tracks,
  fps,
  selected,
  mergeable,
  mergeWith,
  onSelect,
  onMergeWith,
}: TrackListProps) {
  const { t } = useTranslation()
  return (
    <>
      {tracks.map((track) => (
        <div
          key={track.id}
          onClick={() => onSelect(track)}
          className={
            selected === track.track_no
              ? 'flex items-center gap-3 rounded-md border border-primary bg-primary/10 p-2'
              : 'flex items-center gap-3 rounded-md border border-border bg-card p-2 hover:bg-accent'
          }
        >
          <img
            src={`/api/tracks/${track.id}/thumb`}
            alt=""
            loading="lazy"
            decoding="async"
            className="h-12 w-16 shrink-0 rounded bg-muted object-cover"
          />
          <span className="w-12 font-medium tabular-nums">{track.identity ?? '—'}</span>
          <span className="w-12 text-xs text-muted-foreground tabular-nums">#{track.track_no}</span>
          <span className="flex-1 text-sm text-muted-foreground tabular-nums">
            {((track.frame_to - track.frame_from) / fps).toFixed(1)} с
          </span>
          {mergeable.has(track.track_no) && (
            <Button
              size="sm"
              variant={mergeWith === track.track_no ? 'default' : 'outline'}
              title={t('editor.mergeWith')}
              aria-label={t('editor.mergeChoose', { no: track.track_no })}
              onClick={(event) => {
                event.stopPropagation()
                onMergeWith(track.track_no)
              }}
            >
              <Merge size={16} />
            </Button>
          )}
          {track.hidden && <Badge variant="destructive">{t('editor.hiddenBadge')}</Badge>}
          {track.number != null ? (
            <Badge>№{track.number}</Badge>
          ) : (
            <Badge variant="muted">
              {track.identity ? t('editor.noNumber') : t('editor.unassigned')}
            </Badge>
          )}
        </div>
      ))}
    </>
  )
})
