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

/**
 * Jobs by video: those with work left first, in the order the worker takes them, then the
 * most recent (jobs arrive oldest first).
 * DE: Jobs je Video: offene zuerst, in der Reihenfolge der Abarbeitung, dann die neuesten.
 */
export function groupJobs(jobs: Job[]): JobGroup[] {
  const groups = new Map<string, JobGroup>()
  const order = new Map<string, number>()
  const turn = new Map<string, number>()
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
    if (isActive(job) && !turn.has(job.video_id)) {
      turn.set(job.video_id, index)
    }
    // Exports are separate files, a new one does not replace an old one.
    // DE: Exporte sind eigene Dateien; ein neuer ersetzt keinen alten.
    const replaced =
      job.kind !== 'export' &&
      jobs.slice(index + 1).some((other) => other.video_id === job.video_id && other.kind === job.kind)
    const settled = job.status === 'done' || (!isActive(job) && replaced)
    ;(settled ? group.past : group.open).push(job)
  })
  // A correction of one video is computed before the next video, so what runs is not always
  // the oldest.
  // DE: Eine Korrektur wird vor dem nächsten Video berechnet; das Laufende ist nicht immer
  // das älteste.
  const rank = (group: JobGroup) =>
    group.open.some((job) => job.status === 'running')
      ? 0
      : group.open.some(isActive)
        ? 1
        : group.open.length > 0
          ? 2
          : 3
  return [...groups.values()].sort(
    (a, b) =>
      rank(a) - rank(b) ||
      (rank(a) <= 1
        ? turn.get(a.videoId)! - turn.get(b.videoId)!
        : order.get(b.videoId)! - order.get(a.videoId)!),
  )
}
