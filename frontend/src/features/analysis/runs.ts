import type { RallyScore } from '@/lib/api'

/** From this many points in a row on it is called a run. */
export const RUN_POINTS = 3

export interface PointRun {
  teamId: string
  points: number
  first: RallyScore
  last: RallyScore
  /** Who served from the second point on; null: not known. */
  server: number | null
}

/**
 * Points in a row by one team, longest first. A rally whose winner nobody knows ends a run, as
 * the other team may have won it; a replayed one, which nobody won, does not.
 * DE: Punkte in Folge, längste Serie zuerst. Ein Ballwechsel mit unbekanntem Gewinner beendet
 * die Serie, ein wiederholter, den niemand gewann, nicht.
 */
export function pointRuns(rallies: RallyScore[]): PointRun[] {
  const runs: PointRun[] = []
  let going = false
  for (const rally of rallies) {
    const run = runs[runs.length - 1]
    if (run && rally.set_no !== run.last.set_no) {
      going = false
    }
    const teamId = rally.point_team_id
    if (!teamId) {
      going &&= rally.point_source === 'manual'
      continue
    }
    if (!going || run.teamId !== teamId) {
      runs.push({ teamId, points: 1, first: rally, last: rally, server: null })
      going = true
      continue
    }
    run.points += 1
    run.last = rally
    // Whoever wins a point serves next and keeps serving until the run ends.
    // DE: Wer punktet, schlägt auf, und zwar derselbe Spieler bis zum Ende der Serie.
    if (rally.serving_team_id === teamId) {
      run.server = rally.server_number ?? run.server
    }
  }
  return runs
    .filter(({ points }) => points >= RUN_POINTS)
    .sort((a, b) => b.points - a.points)
}
