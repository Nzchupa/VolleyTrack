import type { Event, Video } from '@/lib/api'

export type StepKey = 'videos' | 'teams' | 'calibration' | 'processing' | 'numbers' | 'rallies'

export interface Step {
  key: StepKey
  done: boolean
  /** The earlier steps this one needs are done, so it can be worked on now. */
  open: boolean
  /** Done and total, where the step is counted. */
  count?: [number, number]
  /** First video that still needs this step. */
  videoId?: string
}

const PLAYERS_PER_MATCH = 12
const CALIBRATED = ['calibrated', 'processing', 'processed']

interface Facts {
  event: Pick<Event, 'kind' | 'team_a_id' | 'team_b_id'>
  videos: Video[]
  numbered: number
  rallies: number
}

/**
 * What an event still needs for full statistics, in working order. A training has no two
 * teams and no automatic rallies, so those steps are left out there.
 * DE: Was einer Veranstaltung noch zur vollen Statistik fehlt, in Arbeitsreihenfolge. Ein
 * Training hat keine zwei Teams und keine automatischen Ballwechsel.
 */
export function readiness({ event, videos, numbered, rallies }: Facts): Step[] {
  const match = event.kind === 'match'
  // A file that could not be read will never be calibrated and must not block the rest.
  // DE: Eine unlesbare Datei wird nie kalibriert und darf den Rest nicht aufhalten.
  const usable = videos.filter((video) => video.status !== 'failed')
  const calibrated = usable.filter((video) => CALIBRATED.includes(video.status))
  const processed = usable.filter((video) => video.status === 'processed')
  const ready = usable.find((video) => video.status === 'proxy_ready')
  const steps: Step[] = [
    { key: 'videos', done: usable.length > 0, open: true, count: [usable.length, usable.length] },
    { key: 'teams', done: Boolean(event.team_a_id && event.team_b_id), open: true },
    {
      key: 'calibration',
      done: usable.length > 0 && calibrated.length === usable.length,
      open: ready !== undefined,
      count: [calibrated.length, usable.length],
      videoId: ready?.id,
    },
    {
      key: 'processing',
      done: usable.length > 0 && processed.length === usable.length,
      // One calibrated file is enough: the start takes it over for the others.
      // DE: Eine kalibrierte Datei genügt: der Start übernimmt sie für die anderen.
      open: calibrated.length > 0 && usable.length > processed.length,
      count: [processed.length, usable.length],
      videoId: (usable.find((video) => video.status === 'calibrated') ?? ready)?.id,
    },
    {
      key: 'numbers',
      done: match ? numbered >= PLAYERS_PER_MATCH : numbered > 0,
      open: processed.length > 0,
      count: match ? [numbered, PLAYERS_PER_MATCH] : undefined,
      videoId: processed[0]?.id,
    },
    { key: 'rallies', done: rallies > 0, open: processed.length > 0, videoId: processed[0]?.id },
  ]
  return match ? steps : steps.filter((step) => step.key !== 'teams' && step.key !== 'rallies')
}
