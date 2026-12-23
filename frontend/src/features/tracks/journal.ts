import type { TrackEdit } from '@/lib/api'

export interface JournalEntry {
  /** Undoing this edit undoes the whole entry. */
  id: string
  op: TrackEdit['op']
  trackNos: number[]
  number?: number
  teamId?: string
  identity?: string
  frame?: number
}

/**
 * Edits as the actions the user made, newest first: one number given to a whole slot is
 * stored as one edit per track (same ``batch``), but was one click.
 * DE: Edits als Aktionen des Nutzers, neueste zuerst: eine Nummer für einen ganzen Slot liegt
 * als ein Edit je Track vor (gleicher ``batch``), war aber ein Klick.
 */
export function journal(edits: TrackEdit[]): JournalEntry[] {
  const entries: JournalEntry[] = []
  const byBatch = new Map<string, JournalEntry>()
  for (const edit of edits) {
    const { track_no, track_nos, number, team_id, identity, frame_idx, batch } = edit.payload as {
      track_no?: number
      track_nos?: number[]
      number?: number
      team_id?: string
      identity?: string
      frame_idx?: number
      batch?: string
    }
    const trackNos = track_nos ?? (track_no != null ? [track_no] : [])
    // A lineup gives different numbers in one batch: those stay separate lines.
    // DE: Eine Aufstellung vergibt in einem Batch verschiedene Nummern: getrennte Zeilen.
    const key = batch && `${batch}:${edit.op}:${number ?? ''}:${team_id ?? ''}`
    const known = key ? byBatch.get(key) : undefined
    if (known) {
      known.trackNos.push(...trackNos)
      continue
    }
    const entry = {
      id: edit.id,
      op: edit.op,
      trackNos: [...trackNos],
      number,
      teamId: team_id,
      identity,
      frame: frame_idx,
    }
    entries.push(entry)
    if (key) byBatch.set(key, entry)
  }
  return entries.reverse()
}
