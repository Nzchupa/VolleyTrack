import type { OverlayBox, OverlayFrame } from '@/lib/api'

// A missing frame shows the boxes of the previous frame for this many frames, so a
// single dropped frame (stride 2, rounding at the frame edge) never blanks the overlay.
// DE: Ein fehlender Frame zeigt so viele Frames lang die Boxen des vorherigen Frames.
export const HOLD_FRAMES = 2

export type OverlayIndex = Map<number, OverlayBox[]>

export function indexOverlay(data: OverlayFrame | undefined): OverlayIndex {
  const index: OverlayIndex = new Map()
  for (const [frameIdx, boxes] of data?.frames ?? []) {
    index.set(frameIdx, boxes)
  }
  return index
}

/**
 * Frame shown at media time ``time``. Frame k is on screen for [k/fps, (k+1)/fps), so
 * floor — not round, which switched to the next frame's boxes half a frame early.
 * DE: Frame k ist im Intervall [k/fps, (k+1)/fps) sichtbar, daher floor statt round.
 */
export function frameAt(time: number, fps: number): number {
  return Math.floor(time * fps + 1e-3)
}

export function boxesAt(index: OverlayIndex, frameIdx: number): OverlayBox[] {
  for (let back = 0; back <= HOLD_FRAMES; back += 1) {
    const boxes = index.get(frameIdx - back)
    if (boxes) {
      return boxes
    }
  }
  return []
}
