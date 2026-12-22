import type { TrackInfo } from '@/lib/api'

export interface MergeCandidate {
  track: TrackInfo
  // Frames between the two tracks; negative when the candidate comes first.
  // DE: Frames zwischen beiden Tracks; negativ, wenn der Kandidat davor liegt.
  gap: number
}

// Tracks that could be the same player as `selected`: not on screen at the same time, the
// same slot first, then the closest in time.
// DE: Tracks, die derselbe Spieler sein könnten: nicht gleichzeitig im Bild, zuerst der
// gleiche Slot, dann die zeitlich nächsten.
export function mergeCandidates(selected: TrackInfo, tracks: TrackInfo[]): MergeCandidate[] {
  return tracks
    .filter((track) => track.track_no !== selected.track_no && !track.hidden)
    .map((track) => ({
      track,
      gap:
        track.frame_from > selected.frame_to
          ? track.frame_from - selected.frame_to
          : track.frame_to < selected.frame_from
            ? track.frame_to - selected.frame_from
            : 0,
    }))
    .filter((candidate) => candidate.gap !== 0)
    .sort((a, b) => {
      const sameSlot = (candidate: MergeCandidate) =>
        selected.identity != null && candidate.track.identity === selected.identity ? 0 : 1
      return sameSlot(a) - sameSlot(b) || Math.abs(a.gap) - Math.abs(b.gap)
    })
}
