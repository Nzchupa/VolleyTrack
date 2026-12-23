import type { HighlightReason, Highlights, Note, RallyScore, Video } from '@/lib/api'

// As in services/reels.py: air around a rally and around a moment.
// DE: Wie in services/reels.py: Luft um Ballwechsel und Momente.
const RALLY_AIR_S = [1, 2]
const NOTE_AIR_S = [7, 3]
const ACTION_AIR_S = [4, 3]

export interface ReelRow {
  kind: 'rally' | 'note' | 'action'
  id: string
  /** Number of the rally in the event. */
  no?: number
  videoId: string
  /** Start in seconds. */
  time: number
  /** The clip in seconds, with the air around it. */
  from: number
  to: number
  rally?: RallyScore
  action?: Highlights['actions'][number]
  /** Why the program picked this rally. */
  reasons?: HighlightReason[]
  notes: string[]
  /** The video file is gone, so nothing can be cut from it. */
  noMedia: boolean
}

/** Everything that can go into a reel, in the order of play. */
export function reelRows(videos: Video[], rallies: RallyScore[], notes: Note[]): ReelRow[] {
  const rows: ReelRow[] = []
  for (const video of [...videos].sort((a, b) => a.order_index - b.order_index)) {
    const inVideo: ReelRow[] = []
    rallies.forEach((rally, index) => {
      if (rally.video_id === video.id) {
        inVideo.push({
          kind: 'rally',
          id: rally.id,
          no: index + 1,
          videoId: video.id,
          time: rally.frame_start / rally.fps,
          from: Math.max(rally.frame_start / rally.fps - RALLY_AIR_S[0], 0),
          to: rally.frame_end / rally.fps + RALLY_AIR_S[1],
          rally,
          notes: notes.filter((note) => note.rally_id === rally.id).map((note) => note.text),
          noMedia: video.media_deleted,
        })
      }
    })
    for (const note of notes) {
      if (note.video_id === video.id && !note.rally_id) {
        inVideo.push({
          kind: 'note',
          id: note.id,
          videoId: video.id,
          time: note.frame_idx / note.fps,
          from: Math.max(note.frame_idx / note.fps - NOTE_AIR_S[0], 0),
          to: note.frame_idx / note.fps + NOTE_AIR_S[1],
          notes: [note.text],
          noMedia: video.media_deleted,
        })
      }
    }
    rows.push(...inVideo.sort((a, b) => a.time - b.time))
  }
  return rows
}

/** Seconds of video in the clips; a moment in two of them is shown and counted once. */
export function reelLength(rows: ReelRow[]): number {
  const shownTo = new Map<string, number>()
  let sum = 0
  for (const row of [...rows].sort((a, b) => a.from - b.from)) {
    const start = Math.max(row.from, shownTo.get(row.videoId) ?? 0)
    if (row.to > start) {
      sum += row.to - start
      shownTo.set(row.videoId, row.to)
    }
  }
  return sum
}

/** The `count` rallies most worth seeing, in the order of play; `teamId`: only its points. */
export function bestRallies(
  rows: ReelRow[],
  rated: Highlights['rallies'],
  count: number,
  teamId: string,
): ReelRow[] {
  const byId = new Map(rated.map((rally) => [rally.id, rally]))
  const score = (row: ReelRow) => byId.get(row.id)?.score ?? 0
  const best = rows
    .filter((row) => row.rally && !row.noMedia && (!teamId || row.rally.point_team_id === teamId))
    .sort((a, b) => score(b) - score(a) || b.to - b.from - (a.to - a.from))
    .slice(0, count)
  const chosen = new Set(best.map((row) => row.id))
  return rows
    .filter((row) => chosen.has(row.id))
    .map((row) => ({ ...row, reasons: byId.get(row.id)?.reasons }))
}

/** Which actions belong together; the rest shows up only under "all". */
export const ACTION_GROUPS = {
  attacks: ['attack', 'tip'],
  serves: ['serve', 'ace'],
  receptions: ['reception'],
  sets: ['set'],
  digs: ['dig'],
  blocks: ['block'],
} as const
export type ActionGroup = keyof typeof ACTION_GROUPS | 'all'

/** `player:<team>:<number>` as in the statistics; also `:null` (no number) and `:all` (team). */
export function isOfPlayer(action: { team_id: string; number: number | null }, key: string) {
  return (
    key === `player:${action.team_id}:${action.number}` || key === `player:${action.team_id}:all`
  )
}

export function inGroup(kind: string, group: ActionGroup): boolean {
  return group === 'all' || (ACTION_GROUPS[group] as readonly string[]).includes(kind)
}

/** Actions as clips of their own, in the order of play. */
export function actionRows(
  videos: Video[],
  rallies: RallyScore[],
  actions: Highlights['actions'],
): ReelRow[] {
  return [...videos]
    .sort((a, b) => a.order_index - b.order_index)
    .flatMap((video) =>
      actions
        .filter((action) => action.video_id === video.id)
        .sort((a, b) => a.frame_idx - b.frame_idx)
        .map((action): ReelRow => {
          const time = action.frame_idx / (video.fps || 25)
          const index = rallies.findIndex((rally) => rally.id === action.rally_id)
          return {
            kind: 'action',
            id: action.id,
            no: index < 0 ? undefined : index + 1,
            videoId: video.id,
            time,
            from: Math.max(time - ACTION_AIR_S[0], 0),
            to: time + ACTION_AIR_S[1],
            rally: rallies[index],
            action,
            notes: [],
            noMedia: video.media_deleted,
          }
        }),
    )
}

/** The player with the most attacks of the first team that has numbered players. */
export function firstPlayer(actions: Highlights['actions'], teamIds: string[]): string {
  for (const teamId of teamIds) {
    const attacks = new Map<number, number>()
    for (const { team_id, number, kind } of actions) {
      if (team_id === teamId && number != null) {
        attacks.set(number, (attacks.get(number) ?? 0) + (inGroup(kind, 'attacks') ? 1 : 0))
      }
    }
    const best = [...attacks].sort((a, b) => b[1] - a[1] || a[0] - b[0])[0]
    if (best) {
      return `player:${teamId}:${best[0]}`
    }
  }
  return actions[0] ? `player:${actions[0].team_id}:all` : ''
}
