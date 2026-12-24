import { useEffect, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RotateCcw, Trash2, XCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { BackButton } from '@/components/BackButton'
import { EmptyState } from '@/components/EmptyState'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'
import { useRemaining } from '@/features/jobs/eta'
import { groupJobs, isActive } from '@/features/jobs/groupJobs'
import { JobError } from '@/features/jobs/JobError'
import { stageText } from '@/features/jobs/stageText'
import { jobsApi, type Job } from '@/lib/api'
import { durationText } from '@/lib/format'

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

  const hasFinished = (jobs.data ?? []).some((job) => !isActive(job))

  const retry = useMutation({
    mutationFn: (id: string) => jobsApi.retry(id),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['jobs'] }),
    onError: (error) => toast.error(error.message),
  })

  const remaining = useRemaining(jobs.data ?? [])

  const row = (job: Job) => {
    const left = remaining(job)
    return (
      <div key={job.id}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="min-w-0 basis-full text-sm font-medium sm:flex-1 sm:basis-0">
            {t(`job.kind.${job.kind}`, job.kind)}
            {job.preset ? ` · ${t(`preset.${job.preset}`, job.preset)}` : ''}
          </span>
          <Badge variant={STATUS_VARIANT[job.status] ?? 'muted'}>
            {t(`job.status.${job.status}`, { defaultValue: job.status })}
          </Badge>
          {(job.status === 'failed' || job.status === 'cancelled') && (
            <Button size="sm" variant="outline" onClick={() => retry.mutate(job.id)}>
              <RotateCcw size={16} />
              {t('job.retry')}
            </Button>
          )}
          {isActive(job) ? (
            <Button size="sm" variant="ghost" onClick={() => cancel.mutate(job.id)}>
              <XCircle size={16} />
              {t('job.cancel')}
            </Button>
          ) : (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => remove.mutate(job.id)}
              aria-label={t('job.remove')}
              title={t('job.remove')}
            >
              <Trash2 size={16} />
            </Button>
          )}
        </div>
        {job.status === 'running' && <Progress value={job.progress * 100} className="mt-2" />}
        {(job.status === 'running' || job.status === 'done') && (
          <p className="mt-1 flex flex-wrap justify-between gap-x-3 text-xs text-muted-foreground tabular-nums">
            <span>
              {job.status === 'running' && `${Math.floor(job.progress * 100)} % · `}
              {stageText(t, job.stage)}
            </span>
            {left !== null && <span>{t('job.left', { time: durationText(t, left) })}</span>}
          </p>
        )}
        <JobError job={job} />
      </div>
    )
  }

  return (
    <div>
      <BackButton fallback="/" />
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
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

      <p className="mt-1 max-w-prose text-muted-foreground">{t('pages.queue.intro')}</p>

      {jobs.isError && (
        <p role="alert" className="mt-4 text-sm text-destructive">
          {t('job.offline')}
        </p>
      )}
      {jobs.data && jobs.data.length > 0 ? (
        <div className="mt-4 space-y-3">
          {groupJobs(jobs.data).map((group) => (
            <Card key={group.videoId}>
              <div className="min-w-0">
                {group.eventId ? (
                  <Link
                    to={`/events/${group.eventId}`}
                    className="font-semibold break-words hover:underline"
                  >
                    {group.eventTitle}
                  </Link>
                ) : null}
                <p className="text-sm break-words text-muted-foreground">{group.videoName}</p>
              </div>
              {group.open.length > 0 ? (
                <div className="mt-3 space-y-3">{group.open.map(row)}</div>
              ) : (
                <p className="mt-2 text-sm">{t('job.allDone')}</p>
              )}
              {group.past.length > 0 && (
                <details className="mt-3">
                  <summary className="cursor-pointer text-sm text-muted-foreground">
                    {t('job.past', { count: group.past.length })}
                  </summary>
                  <div className="mt-3 space-y-3">{group.past.map(row)}</div>
                </details>
              )}
            </Card>
          ))}
        </div>
      ) : jobs.isError ? null : jobs.isPending ? (
        <p className="mt-6 text-muted-foreground">{t('common.loading')}</p>
      ) : (
        <EmptyState text={t('pages.queue.empty')}>
          <Link to="/" className={buttonVariants()}>
            {t('pages.queue.toEvents')}
          </Link>
        </EmptyState>
      )}
    </div>
  )
}
