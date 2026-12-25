import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { ralliesApi, type Rally, type RallyUpdate } from '@/lib/api'

/** Everything that changes with a rally or its point winner. */
export const DERIVED_FROM_RALLIES = [
  // New borders queue a new look at the actions (DE: neue Grenzen lösen eine Neuberechnung aus).
  'jobs',
  'score',
  'rallies',
  'event-stats',
  'heatmap',
  'actions',
  'event-actions',
  'event-shots',
  'event-defence',
  'highlights',
  'review',
  'score-check',
]

/** Patch a rally and refresh everything derived from it (score, stats, timeline). */
export function useRallyUpdate() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: RallyUpdate }) => ralliesApi.update(id, data),
    onSuccess: (saved) => {
      // Shown at once; the refetch below confirms it.
      // DE: Sofort sichtbar; das Neuladen unten bestätigt es.
      queryClient.setQueryData<Rally[]>(['rallies', saved?.video_id], (list) =>
        list?.map((rally) => (rally.id === saved.id ? saved : rally)),
      )
      for (const key of DERIVED_FROM_RALLIES) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
    },
    onError: () => toast.error(t('score.saveFailed')),
  })
}
