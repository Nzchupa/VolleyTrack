import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { ralliesApi, type RallyUpdate } from '@/lib/api'

/** Patch a rally and refresh everything derived from it (score, stats, timeline). */
export function useRallyUpdate() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, data }: { id: string; data: RallyUpdate }) => ralliesApi.update(id, data),
    onSuccess: () => {
      for (const key of ['score', 'rallies', 'event-stats']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
    },
    onError: () => toast.error(t('score.saveFailed')),
  })
}
