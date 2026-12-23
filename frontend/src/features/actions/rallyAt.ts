import type { Rally } from '@/lib/api'

// Same as RALLY_SLACK_S on the server (services/actions.py), so the list under the video and
// the statistics put a tag into the same rally.
// DE: Wie RALLY_SLACK_S auf dem Server, damit Liste und Statistik gleich zuordnen.
const RALLY_SLACK_S = 3

/** The rally on at ``frame``, else the closest one within the slack. */
export function rallyAt<T extends Pick<Rally, 'frame_start' | 'frame_end'>>(
  rallies: T[],
  frame: number,
  fps: number,
): T | undefined {
  let best: T | undefined
  let bestAway = RALLY_SLACK_S * fps
  for (const rally of rallies) {
    const away = Math.max(rally.frame_start - frame, frame - rally.frame_end, 0)
    if (away < bestAway || (!best && away === bestAway)) {
      best = rally
      bestAway = away
    }
  }
  return best
}
