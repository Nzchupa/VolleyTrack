import type { Job } from '@/lib/api'

import { STAGES } from './stages'

export interface JobNews {
  kind: 'processed' | 'ready' | 'failed'
  videoId: string
  eventId: string | null
  title: string
}

const isOpen = (job: Job) => job.status === 'queued' || job.status === 'running'

/**
 * What to tell the user when the job list changes: a video has come to rest. Edits recompute
 * the statistics too; after each of them a message would only be noise, so just the first
 * statistics after a search for players count.
 * DE: Was dem Nutzer zu melden ist: ein Video ist fertig. Auch Korrekturen berechnen die
 * Statistik neu; nur die erste Statistik nach einer Spielersuche zählt.
 */
export function jobNews(before: Job[], now: Job[]): JobNews[] {
  const stages: readonly string[] = STAGES
  const news: JobNews[] = []
  const wereOpen = before.filter((job) => isOpen(job) && stages.includes(job.kind))
  for (const videoId of new Set(wereOpen.map((job) => job.video_id))) {
    const jobs = now.filter((job) => job.video_id === videoId && stages.includes(job.kind))
    if (jobs.length === 0 || jobs.some(isOpen)) {
      continue
    }
    const ended = jobs.filter((job) => wereOpen.some((old) => old.id === job.id))
    const last = ended.at(-1)
    if (!last) {
      continue
    }
    const sinceSearch = jobs.slice(jobs.map((job) => job.kind).lastIndexOf('detect'))
    let kind: JobNews['kind'] | null = null
    if (ended.some((job) => job.status === 'failed')) {
      kind = 'failed'
    } else if (last.status === 'done' && last.kind === 'proxy') {
      kind = 'ready'
    } else if (
      last.status === 'done' &&
      last.kind === 'stats' &&
      sinceSearch[0].kind === 'detect' &&
      sinceSearch.filter((job) => job.kind === 'stats').length === 1
    ) {
      kind = 'processed'
    }
    if (kind) {
      news.push({
        kind,
        videoId,
        eventId: last.event_id ?? null,
        title: last.event_title ?? last.video_name ?? '',
      })
    }
  }
  return news
}
