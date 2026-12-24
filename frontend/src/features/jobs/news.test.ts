import { expect, it } from 'vitest'

import type { Job } from '@/lib/api'

import { jobNews } from './news'

let count = 0
const job = (kind: string, status: string, changes: Partial<Job> = {}) =>
  ({
    id: `j${(count += 1)}`,
    video_id: 'v',
    event_id: 'e',
    event_title: 'Фінал',
    kind,
    status,
    progress: 0,
    ...changes,
  }) as Job
const as = (item: Job, status: string) => ({ ...item, status }) as Job

it('tells once that the statistics are ready, not after every correction', () => {
  const detect = job('detect', 'done')
  const stats = job('stats', 'running')
  expect(jobNews([detect, stats], [detect, stats])).toEqual([])
  const done = [detect, as(stats, 'done')]
  expect(jobNews([detect, stats], done)).toEqual([
    { kind: 'processed', videoId: 'v', eventId: 'e', title: 'Фінал' },
  ])
  expect(jobNews(done, done)).toEqual([])

  const again = job('stats', 'running')
  expect(jobNews([...done, again], [...done, as(again, 'done')])).toEqual([])
})

it('tells when a video can be marked up and when processing stopped', () => {
  const proxy = job('proxy', 'running')
  expect(jobNews([proxy], [as(proxy, 'done')])[0].kind).toBe('ready')
  const detect = job('detect', 'running')
  const track = job('track', 'queued')
  expect(
    jobNews([detect, track], [as(detect, 'failed'), as(track, 'cancelled')]).map((n) => n.kind),
  ).toEqual(['failed'])
})

it('stays silent about cancelled work and exports', () => {
  const detect = job('detect', 'running')
  expect(jobNews([detect], [as(detect, 'cancelled')])).toEqual([])
  const film = job('export', 'running')
  expect(jobNews([film], [as(film, 'done')])).toEqual([])
})
