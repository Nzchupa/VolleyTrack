import { useEffect } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw, XCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Progress } from '@/components/ui/progress'
import { jobsApi, type Job } from '@/lib/api'

const STATUS_VARIANT: Record<string, 'default' | 'secondary' | 'muted' | 'destructive'> = {
  queued: 'muted',
  running: 'default',
  done: 'secondary',
  failed: 'destructive',
  cancelled: 'muted',
}

export default function QueuePage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()

  const jobs = useQuery({ queryKey: ['jobs'], queryFn: () => jobsApi.list() })

  useEffect(() => {
    if (typeof WebSocket === 'undefined') {
      return
    }
    const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const socket = new WebSocket(`${protocol}://${window.location.host}/api/ws/jobs`)
    socket.onmessage = (event) => {
      const data = JSON.parse(event.data) as Job[]
      queryClient.setQueryData(['jobs'], data)
    }
    return () => socket.close()
  }, [queryClient])

  const cancel = useMutation({
    mutationFn: (id: string) => jobsApi.cancel(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['jobs'] }),
  })

  const retry = useMutation({
    mutationFn: (id: string) => jobsApi.retry(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['jobs'] }),
    onError: (error) => toast.error(error.message),
  })

  return (
    <div>
      <h1 className="text-2xl font-bold md:text-3xl">{t('pages.queue.title')}</h1>

      {jobs.data && jobs.data.length > 0 ? (
        <div className="mt-4 space-y-2">
          {jobs.data.map((job) => (
            <div key={job.id} className="rounded-lg border border-border bg-card p-3">
              <div className="flex items-center gap-2">
                <span className="flex-1 font-medium">
                  {t(`job.kind.${job.kind}`, job.kind)}
                  {job.preset ? ` · ${job.preset}` : ''}
                </span>
                <Badge variant={STATUS_VARIANT[job.status] ?? 'muted'}>{t(`job.status.${job.status}`, { defaultValue: job.status })}
                </Badge>
                <button
                  type="button"
                  onClick={() => cancel.mutate(job.id)}
                  className="rounded p-1 hover:bg-accent disabled:opacity-30"
                  disabled={job.status === 'done' || job.status === 'cancelled'}
                  aria-label={t('job.cancel')}
                >
                  <XCircle size={16} />
                </button>
                <button
                  type="button"
                  onClick={() => retry.mutate(job.id)}
                  className="rounded p-1 hover:bg-accent disabled:opacity-30"
                  disabled={job.status !== 'failed' && job.status !== 'cancelled'}
                  aria-label={t('job.retry')}
                >
                  <RotateCcw size={16} />
                </button>
              </div>
              <Progress value={job.progress * 100} className="mt-2" />
              <p className="mt-1 text-xs text-muted-foreground">{job.stage ?? ''}</p>
            </div>
          ))}
        </div>
      ) : (
        <div className="mt-6 flex items-center justify-center rounded-lg border border-dashed border-border p-10 text-center">
          <p className="text-muted-foreground">{t('pages.queue.empty')}</p>
        </div>
      )}
    </div>
  )
}
