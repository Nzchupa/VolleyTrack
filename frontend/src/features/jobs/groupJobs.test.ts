import { describe, expect, it } from 'vitest'

import type { Job } from '@/lib/api'

import { groupJobs } from './groupJobs'

const job = (id: string, video_id: string, kind: string, status: string): Job => ({
  id,
  video_id,
  kind,
  status,
  preset: null,
  progress: 0,
  stage: null,
  error: null,
})

describe('groupJobs', () => {
  it('puts videos with work left first and hides a failure that a later run replaced', () => {
    const groups = groupJobs([
      job('1', 'a', 'detect', 'failed'),
      job('2', 'a', 'detect', 'running'),
      job('3', 'b', 'proxy', 'failed'),
      job('4', 'c', 'proxy', 'done'),
    ])
    expect(groups.map((group) => group.videoId)).toEqual(['a', 'b', 'c'])
    expect(groups[0].open.map((item) => item.id)).toEqual(['2'])
    expect(groups[0].past.map((item) => item.id)).toEqual(['1'])
    expect(groups[1].open.map((item) => item.id)).toEqual(['3'])
  })

  it('lists the files of a match in the order they are processed', () => {
    const groups = groupJobs([
      job('1', 'old', 'detect', 'done'),
      job('2', 'a', 'detect', 'running'),
      job('3', 'a', 'stats', 'queued'),
      job('4', 'b', 'detect', 'queued'),
      job('5', 'c', 'detect', 'queued'),
    ])
    expect(groups.map((group) => group.videoId)).toEqual(['a', 'b', 'c', 'old'])
  })
})
