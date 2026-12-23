import type { Note, RallyScore, Video } from '@/lib/api'

// As in services/reels.py: air around a rally and around a moment.
// DE: Wie in services/reels.py: Luft um Ballwechsel und Momente.
const RALLY_AIR_S = 3
const MOMENT_S = 10

export interface ReelRow {
  kind: 'rally' | 'note'
  id: string
  /** Number of the rally in the event. */
  no?: number
  videoId: string
  /** Start in seconds. */
  time: number
  /** Rough length of the clip in seconds. */
  length: number
  rally?: RallyScore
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
          length: (rally.frame_end - rally.frame_start) / rally.fps + RALLY_AIR_S,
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
          length: MOMENT_S,
          notes: [note.text],
          noMedia: video.media_deleted,
        })
      }
    }
    rows.push(...inVideo.sort((a, b) => a.time - b.time))
  }
  return rows
}
