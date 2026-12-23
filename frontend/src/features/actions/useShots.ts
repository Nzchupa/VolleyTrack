import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { parseScope } from '@/features/analysis/scope'
import { shotsApi } from '@/lib/api'

export function useShots(eventId: string, part: string) {
  return useQuery({
    queryKey: ['event-shots', eventId, part],
    queryFn: () => shotsApi.event(eventId, parseScope(part)),
    placeholderData: keepPreviousData,
  })
}

/** Below this an action found by the program is drawn as uncertain (as under the video). */
const UNSURE = 0.6

export const isUnsure = (item: { source: string; confidence: number | null }) =>
  item.source === 'auto' && (item.confidence ?? 1) < UNSURE
