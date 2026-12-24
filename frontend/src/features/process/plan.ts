import type { Preflight, PreflightVideo } from '@/lib/api'

/** Files the start is about unless the owner says otherwise: those without results yet. */
export function preselected(check: Preflight): PreflightVideo[] {
  const ready = check.videos.filter((video) => video.reason === null)
  // One video was asked for by name, so it is meant even when it has results already.
  // DE: Ein einzeln angefordertes Video ist gemeint, auch wenn es schon Ergebnisse hat.
  return check.videos.length === 1 ? ready : ready.filter((video) => !video.processed)
}

export function enoughSpace(check: Preflight, chosen: PreflightVideo[]): boolean {
  const needed = chosen.reduce((sum, video) => sum + video.needed_bytes, 0)
  return check.disk.free_bytes >= needed + check.disk.reserve_bytes
}

/**
 * Nothing to tell and nothing to decide: the run starts without another click. A calibration
 * taken over is shown first, because the teams may have changed sides between two files.
 * DE: Nichts zu melden und nichts zu entscheiden: der Lauf startet ohne weiteren Klick. Eine
 * übernommene Kalibrierung wird erst gezeigt, die Teams könnten die Seiten getauscht haben.
 */
export function startsByItself(check: Preflight): boolean {
  const chosen = preselected(check)
  return (
    chosen.length > 0 &&
    !check.teams_missing &&
    enoughSpace(check, chosen) &&
    check.videos.every(
      (video) =>
        video.warnings.length === 0 &&
        video.calibration === null &&
        (video.reason === null || video.reason === 'already_processing'),
    )
  )
}
