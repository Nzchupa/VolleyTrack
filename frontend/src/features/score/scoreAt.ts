import type { RallyScore } from '@/lib/api'

/** Score shown at one moment of one video (SPEC §5.8a). */
export interface ScoreState {
  setNo: number
  points: [number, number]
  sets: [number, number]
  /** Team serving now (during a rally) or next (between rallies), if known. */
  servingTeamId: string | null
  serverNumber: number | null
  /** The rally under the playhead, or the last one before it in this video. */
  rally: RallyScore | null
  rallyNo: number | null
  live: boolean
}

const ZERO: [number, number] = [0, 0]

/**
 * Derive the scoreboard at `frame` of `videoId` from the event's ordered rallies.
 *
 * During a rally the score before it is shown; after it, the score after it. Before the
 * first rally of a video, the last state of earlier videos (by `videoOrder`) carries over.
 * DE: Anzeigestand bei `frame` von `videoId` aus den geordneten Ballwechseln ableiten;
 * während eines Ballwechsels der Stand davor, danach der Stand danach.
 */
export function scoreAt(
  rallies: RallyScore[],
  videoId: string,
  frame: number,
  videoOrder: string[],
): ScoreState {
  let index = -1
  for (let i = 0; i < rallies.length; i += 1) {
    const rally = rallies[i]
    if (rally.video_id === videoId && rally.frame_start <= frame) {
      index = i
    }
  }

  if (index === -1) {
    const position = videoOrder.indexOf(videoId)
    const earlier = new Set(position > 0 ? videoOrder.slice(0, position) : [])
    let last: RallyScore | null = null
    for (const rally of rallies) {
      if (earlier.has(rally.video_id)) {
        last = rally
      }
    }
    return after(last, null, null)
  }

  const rally = rallies[index]
  if (frame <= rally.frame_end) {
    return {
      setNo: rally.set_no ?? 1,
      points: rally.points_before ?? ZERO,
      sets: rally.sets_before ?? ZERO,
      servingTeamId: rally.serving_team_id,
      serverNumber: rally.server_number ?? null,
      rally,
      rallyNo: index + 1,
      live: true,
    }
  }
  return after(rally, rally, index + 1)
}

function after(last: RallyScore | null, rally: RallyScore | null, rallyNo: number | null) {
  if (!last) {
    return {
      setNo: 1,
      points: ZERO,
      sets: ZERO,
      servingTeamId: null,
      serverNumber: null,
      rally,
      rallyNo,
      live: false,
    } satisfies ScoreState
  }
  // A finished set shows its final points until the next rally starts the new set.
  // DE: Ein beendeter Satz zeigt seinen Endstand, bis der nächste Ballwechsel beginnt.
  return {
    setNo: last.set_no ?? 1,
    points: last.points_after ?? ZERO,
    sets: last.sets_after ?? ZERO,
    // The rally winner serves next.
    // DE: Wer den Ballwechsel gewinnt, schlägt als Nächstes auf.
    servingTeamId: last.point_team_id ?? null,
    serverNumber: null,
    rally,
    rallyNo,
    live: false,
  } satisfies ScoreState
}
