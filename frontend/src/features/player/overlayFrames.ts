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

/**
 * Box under a point of the picture; of overlapping ones the smallest, which is the player
 * further away and otherwise impossible to hit.
 * DE: Box unter einem Bildpunkt; bei Überlappung die kleinste, also der entferntere Spieler,
 * der sonst nicht zu treffen wäre.
 */
export function boxAt(boxes: OverlayBox[], x: number, y: number): OverlayBox | null {
  const area = ([, x1, y1, x2, y2]: OverlayBox) => (x2 - x1) * (y2 - y1)
  return boxes
    .filter(([, x1, y1, x2, y2]) => x >= x1 && x <= x2 && y >= y1 && y <= y2)
    .reduce<OverlayBox | null>((best, box) => (best && area(best) <= area(box) ? best : box), null)
}

// COCO-17 bones drawn for the skeleton overlay (keypoint index pairs).
// DE: COCO-17-Knochen für das Skelett-Overlay (Punktindex-Paare).
export const SKELETON_EDGES: [number, number][] = [
  [5, 6], [5, 7], [7, 9], [6, 8], [8, 10],
  [5, 11], [6, 12], [11, 12],
  [11, 13], [13, 15], [12, 14], [14, 16],
  [0, 1], [0, 2], [1, 3], [2, 4],
]

/** Bones whose both ends are visible, as pixel segments [x1, y1, x2, y2]. */
export function skeletonSegments(kp: number[] | null | undefined): [number, number, number, number][] {
  if (!kp || kp.length < 34) {
    return []
  }
  const out: [number, number, number, number][] = []
  for (const [a, b] of SKELETON_EDGES) {
    const ax = kp[2 * a]
    const ay = kp[2 * a + 1]
    const bx = kp[2 * b]
    const by = kp[2 * b + 1]
    if (ax >= 0 && ay >= 0 && bx >= 0 && by >= 0) {
      out.push([ax, ay, bx, by])
    }
  }
  return out
}

// [x_px, y_px, interpolated 0/1]
export type BallPoint = [number, number, number]
export type BallIndex = Map<number, BallPoint>

export function indexBall(data: OverlayFrame | undefined): BallIndex {
  const index: BallIndex = new Map()
  for (const [frameIdx, x, y, interpolated] of data?.ball ?? []) {
    index.set(frameIdx, [x, y, interpolated])
  }
  return index
}

/**
 * Ball at ``frameIdx`` plus up to ``length`` earlier points (oldest first), stopping at
 * the first frame without a ball so the trail never jumps across a gap.
 * DE: Ball im Frame plus bis zu ``length`` frühere Punkte (älteste zuerst); endet an der
 * ersten Lücke, damit die Spur nicht über Lücken springt.
 */
export function ballTrail(index: BallIndex, frameIdx: number, length: number): BallPoint[] {
  const points: BallPoint[] = []
  for (let back = 0; back <= length; back += 1) {
    const point = index.get(frameIdx - back)
    if (!point) {
      break
    }
    points.unshift(point)
  }
  return points
}
