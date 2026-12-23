import { useRef } from 'react'

import type { Job } from '@/lib/api'

interface Sample {
  progress: number
  atMs: number
}

const MIN_WATCH_MS = 8000
const MIN_PROGRESS = 0.005

/**
 * Remaining seconds from the speed seen since ``first``; null until it can be told.
 * The job's start time is no help: a resumed job starts with most of its work done.
 * DE: Restsekunden aus der seit ``first`` beobachteten Geschwindigkeit; die Startzeit hilft
 * nicht, weil ein fortgesetzter Job schon weit fortgeschritten beginnt.
 */
export function remainingS(first: Sample, now: Sample): number | null {
  const gained = now.progress - first.progress
  const watchedMs = now.atMs - first.atMs
  if (watchedMs < MIN_WATCH_MS || gained < MIN_PROGRESS) {
    return null
  }
  return ((1 - now.progress) * watchedMs) / gained / 1000
}

/** Estimate for each running job, measured while the page is open. */
export function useRemaining(jobs: Job[]): (job: Job) => number | null {
  const first = useRef(new Map<string, Sample>())
  const atMs = Date.now()
  for (const job of jobs) {
    const start = first.current.get(job.id)
    if (job.status !== 'running') {
      first.current.delete(job.id)
    } else if (!start || job.progress < start.progress) {
      first.current.set(job.id, { progress: job.progress, atMs })
    }
  }
  return (job) => {
    const start = first.current.get(job.id)
    return start ? remainingS(start, { progress: job.progress, atMs }) : null
  }
}
