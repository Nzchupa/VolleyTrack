import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { eventsApi } from '@/lib/api'

/** Opens the demo match; the server makes it on the first press. */
export function DemoButton() {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const demo = useMutation({
    mutationFn: eventsApi.demo,
    onSuccess: (event) => {
      for (const key of ['events', 'teams', 'jobs']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      if (!event.video_counts?.processed) toast.success(t('demo.created'))
      navigate(`/events/${event.id}`)
    },
    onError: (error) => toast.error(error.message),
  })
  return (
    <Button variant="outline" disabled={demo.isPending} onClick={() => demo.mutate()}>
      <Play size={16} />
      {t('demo.open')}
    </Button>
  )
}
