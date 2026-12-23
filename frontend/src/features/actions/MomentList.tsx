import type { ReactNode } from 'react'

import { Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { formatClock } from '@/lib/format'

import { watchFrom } from './place'

export interface Moment {
  id: string
  video_id: string
  t_s: number
  number: number | null
}

interface MomentListProps<Item extends Moment> {
  items: Item[]
  /** What happened, with its mark. */
  describe: (item: Item) => ReactNode
  onWatch: (videoId: string, time: number) => void
}

/** The moments behind a map, for the keyboard and for fingers too big for its lines. */
export function MomentList<Item extends Moment>({
  items,
  describe,
  onWatch,
}: MomentListProps<Item>) {
  const { t } = useTranslation()
  return (
    <ul
      aria-label={t('shots.list')}
      className="max-h-96 divide-y divide-border overflow-y-auto rounded-lg border border-border"
    >
      {items.map((item) => (
        <li key={item.id}>
          <button
            type="button"
            onClick={() => onWatch(item.video_id, watchFrom(item))}
            className="flex min-h-11 w-full items-center gap-3 px-3 py-2 text-left text-sm hover:bg-secondary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring lg:min-h-9 lg:py-1"
          >
            <Play size={14} aria-hidden className="shrink-0 text-muted-foreground" />
            <span className="w-14 shrink-0 tabular-nums text-muted-foreground">
              {formatClock(item.t_s)}
            </span>
            <span className="w-20 shrink-0 tabular-nums">
              {item.number != null ? `№${item.number}` : t('shots.unknownPlayer')}
            </span>
            <span className="flex min-w-0 flex-wrap items-center gap-x-2">{describe(item)}</span>
          </button>
        </li>
      ))}
    </ul>
  )
}
