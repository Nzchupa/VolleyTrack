import { useEffect, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw, Trash2, XCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { BackButton } from '@/components/BackButton'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { jobErrorText } from '@/features/jobs/jobError'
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

  const [live, setLive] = useState(false)

  // The socket pushes updates; without it (API restarting) poll instead.
  // DE: Der Socket liefert Updates; ohne ihn (API-Neustart) wird abgefragt.
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: () => jobsApi.list(),
    refetchInterval: live ? false : 3000,
  })

  useEffect(() => {
    if (typeof WebSocket === 'undefined') {
      return
    }
    const protocol = window.location.protocol === 'https:' ? 'wss' : 'ws'
    let socket: WebSocket
    let timer: ReturnType<typeof setTimeout> | undefined
    let stopped = false
    const connect = () => {
      socket = new WebSocket(`${protocol}://${window.location.host}/api/ws/jobs`)
      socket.onmessage = (event) => {
        setLive(true)
        queryClient.setQueryData(['jobs'], JSON.parse(event.data) as Job[])
      }
      socket.onclose = () => {
        if (stopped) return
        setLive(false)
        timer = setTimeout(connect, 3000)
      }
    }
    connect()
    return () => {
      stopped = true
      clearTimeout(timer)
      socket.close()
    }
  }, [queryClient])

  const cancel = useMutation({
    mutationFn: (id: string) => jobsApi.cancel(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['jobs'] }),
    onError: (error) => toast.error(error.message),
  })

  const remove = useMutation({
    mutationFn: (id: string) => jobsApi.remove(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['jobs'] }),
    onError: (error) => toast.error(error.message),
  })

  const clearFinished = useMutation({
    mutationFn: () => jobsApi.clearFinished(),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['jobs'] }),
    onError: (error) => toast.error(error.message),
  })

  const isActive = (job: Job) => job.status === 'queued' || job.status === 'running'
  const hasFinished = (jobs.data ?? []).some((job) => !isActive(job))

  const retry = useMutation({
    mutationFn: (id: string) => jobsApi.retry(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['jobs'] }),
    onError: (error) => toast.error(error.message),
  })

  return (
    <div>
      <BackButton fallback="/" />
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-bold md:text-3xl">{t('pages.queue.title')}</h1>
        <Button
          variant="outline"
          size="sm"
          disabled={!hasFinished || clearFinished.isPending}
          onClick={() => clearFinished.mutate()}
        >
          <Trash2 size={16} />
          {t('job.clearFinished')}
        </Button>
      </div>

      {jobs.isError && (
        <p role="alert" className="mt-4 text-sm text-destructive">
          {t('job.offline')}
        </p>
      )}
      {jobs.data && jobs.data.length > 0 ? (
        <div className="mt-4 space-y-2">
          {jobs.data.map((job) => (
            <div key={job.id} className="rounded-lg border border-border bg-card p-3">
              <div className="flex items-center gap-2">
                <span className="flex-1 font-medium">
                  {t(`job.kind.${job.kind}`, job.kind)}
                  {job.preset ? ` · ${job.preset}` : ''}
                </span>
                <Badge variant={STATUS_VARIANT[job.status] ?? 'muted'}>
                  {t(`job.status.${job.status}`, { defaultValue: job.status })}
                </Badge>
                <button
                  type="button"
                  onClick={() => cancel.mutate(job.id)}
                  className="rounded p-1 hover:bg-accent disabled:opacity-30"
                  disabled={!isActive(job)}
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
                <button
                  type="button"
                  onClick={() => remove.mutate(job.id)}
                  className="rounded p-1 hover:bg-accent disabled:opacity-30"
                  disabled={isActive(job)}
                  aria-label={t('job.remove')}
                >
                  <Trash2 size={16} />
                </button>
              </div>
              <Progress value={job.progress * 100} className="mt-2" />
              <p className="mt-1 text-xs text-muted-foreground">{job.stage ?? ''}</p>
              {job.error && (
                <p className="mt-1 text-sm break-words text-destructive">
                  {jobErrorText(t, job.error)}
                </p>
              )}
            </div>
          ))}
        </div>
      ) : jobs.isError ? null : jobs.isPending ? (
        <p className="mt-6 text-muted-foreground">{t('common.loading')}</p>
      ) : (
        <div className="mt-6 flex items-center justify-center rounded-lg border border-dashed border-border p-10 text-center">
          <p className="text-muted-foreground">{t('pages.queue.empty')}</p>
        </div>
      )}
    </div>
  )
}
