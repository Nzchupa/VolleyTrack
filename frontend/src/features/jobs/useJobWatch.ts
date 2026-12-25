import { useEffect, useRef } from 'react'

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { jobsApi, type Job } from '@/lib/api'

import { jobNews } from './news'
import { latestByStage, overallProgress } from './stages'

const MESSAGE_MS = 15_000
// Not steps of the processing: they have a progress of their own.
// DE: Keine Schritte der Verarbeitung: sie haben einen eigenen Fortschritt.
const SEPARATE = ['export', 'starters']

/** Everything worked out by the jobs. */
const DERIVED_QUERIES = [
  'videos',
  'video',
  'overlay',
  'positions',
  'tracks',
  'lineups',
  'rallies',
  'score',
  'heatmap',
  'event-stats',
  'notes',
  'actions',
  'event-actions',
  'event-shots',
  'event-defence',
  'scout',
  'highlights',
  'review',
  'score-check',
  'profile',
  'compare',
]

/**
 * Follows the jobs on every page: the progress of the running video in percent (null when
 * nothing runs), also in the title of the tab, and a message when a video is ready.
 * When the last job ends, everything derived from it is loaded again, whatever page is open.
 * DE: Endet der letzte Job, wird alles daraus Abgeleitete neu geladen, egal auf welcher Seite.
 */
export function useJobWatch(): number | null {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: () => jobsApi.list(),
    refetchInterval: (query) =>
      query.state.data?.some((job) => job.status === 'queued' || job.status === 'running')
        ? 2000
        : false,
  }).data

  const active = jobs?.some((job) => job.status === 'queued' || job.status === 'running')
  const wasActive = useRef(false)
  useEffect(() => {
    if (wasActive.current && active === false) {
      for (const key of DERIVED_QUERIES) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
    }
    if (active !== undefined) {
      wasActive.current = active
    }
  }, [active, queryClient])

  const before = useRef<Job[]>()
  useEffect(() => {
    if (!jobs) {
      return
    }
    for (const { kind, videoId, eventId, title } of jobNews(before.current ?? [], jobs)) {
      const failed = kind === 'failed'
      const to = failed
        ? '/queue'
        : kind === 'ready'
          ? `/events/${eventId}/videos/${videoId}/calibrate`
          : `/events/${eventId}?tab=overview`
      const show = failed ? toast.error : toast.success
      show(t(`job.notify.${kind}`, { title }), {
        duration: MESSAGE_MS,
        action: failed || eventId
          ? {
              label: t(failed ? 'job.notify.why' : 'job.notify.show'),
              onClick: () => navigate(to),
            }
          : undefined,
      })
    }
    before.current = jobs
  }, [jobs, navigate, t])

  const running = jobs?.find((job) => job.status === 'running')
  const percent =
    running === undefined
      ? null
      : SEPARATE.includes(running.kind)
        ? Math.floor(running.progress * 100)
        : Math.floor(
            overallProgress(latestByStage(jobs!.filter((job) => job.video_id === running.video_id))) *
              100,
          )

  const name = t('app.name')
  useEffect(() => {
    document.title = percent === null ? name : `${percent} % · ${name}`
  }, [percent, name])

  return percent
}
