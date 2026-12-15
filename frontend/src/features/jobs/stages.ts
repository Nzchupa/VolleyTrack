import type { Job } from '@/lib/api'

export const STAGES = ['proxy', 'detect', 'ball', 'track', 'postprocess', 'stats'] as const

/** Latest job per stage for one video (jobs arrive oldest first). */
export function latestByStage(jobs: Job[]): Partial<Record<string, Job>> {
  const out: Partial<Record<string, Job>> = {}
  for (const job of jobs) {
    out[job.kind] = job
  }
  return out
}

/**
 * Overall progress 0–1 over all stages. A stage without a job counts as done when a
 * later stage has one (its job was removed from the queue), otherwise as not started.
 */
export function overallProgress(byStage: Partial<Record<string, Job>>): number {
  let total = 0
  STAGES.forEach((stage, index) => {
    const job = byStage[stage]
    if (!job) {
      const laterExists = STAGES.slice(index + 1).some((later) => byStage[later])
      total += laterExists ? 1 : 0
    } else if (job.status === 'done') {
      total += 1
    } else if (job.status === 'running') {
      total += job.progress
    }
  })
  return total / STAGES.length
}
