import type { Job } from '@/lib/api'

export interface JobGroup {
  videoId: string
  eventId: string | null
  eventTitle: string | null
  videoName: string | null
  /** Steps that run, wait or stopped with nothing newer of their kind. */
  open: Job[]
  /** Finished steps and stops that a later run replaced. */
  past: Job[]
}

export const isActive = (job: Job) => job.status === 'queued' || job.status === 'running'

/** Jobs by video: videos with work left first, then the most recent (jobs arrive oldest first). */
export function groupJobs(jobs: Job[]): JobGroup[] {
  const groups = new Map<string, JobGroup>()
  const order = new Map<string, number>()
  jobs.forEach((job, index) => {
    const group = groups.get(job.video_id) ?? {
      videoId: job.video_id,
      eventId: job.event_id ?? null,
      eventTitle: job.event_title ?? null,
      videoName: job.video_name ?? null,
      open: [],
      past: [],
    }
    groups.set(job.video_id, group)
    order.set(job.video_id, index)
    // Exports are separate files, a new one does not replace an old one.
    // DE: Exporte sind eigene Dateien; ein neuer ersetzt keinen alten.
    const replaced =
      job.kind !== 'export' &&
      jobs.slice(index + 1).some((other) => other.video_id === job.video_id && other.kind === job.kind)
    const settled = job.status === 'done' || (!isActive(job) && replaced)
    ;(settled ? group.past : group.open).push(job)
  })
  const rank = (group: JobGroup) => (group.open.some(isActive) ? 0 : group.open.length > 0 ? 1 : 2)
  return [...groups.values()].sort(
    (a, b) => rank(a) - rank(b) || order.get(b.videoId)! - order.get(a.videoId)!,
  )
}
