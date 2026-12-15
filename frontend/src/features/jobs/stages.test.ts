import { describe, expect, it } from 'vitest'

import type { Job } from '@/lib/api'
import { latestByStage, overallProgress } from './stages'

function job(kind: string, status: string, progress = 0): Job {
  return { id: kind + status, video_id: 'v', kind, preset: null, status, progress, stage: null, error: null }
}

describe('processing stages', () => {
  it('counts done stages and the running fraction', () => {
    const byStage = latestByStage([
      job('proxy', 'done', 1),
      job('detect', 'done', 1),
      job('ball', 'done', 1),
      job('track', 'running', 0.5),
      job('postprocess', 'queued'),
      job('stats', 'queued'),
    ])
    expect(overallProgress(byStage)).toBeCloseTo(3.5 / 6)
  })

  it('treats a removed earlier job as done and uses the latest job per stage', () => {
    const byStage = latestByStage([
      job('postprocess', 'failed'),
      job('postprocess', 'done', 1),
      job('stats', 'done', 1),
    ])
    expect(byStage.postprocess?.status).toBe('done')
    expect(overallProgress(byStage)).toBe(1)
  })
})
