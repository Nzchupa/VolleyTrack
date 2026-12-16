/** Court geometry for the calibration UI — mirrors backend cv/geometry.py. */

export const COURT_WIDTH_M = 9
export const COURT_LENGTH_M = 18
export const NET_Y_M = 9

export interface CourtPoint {
  name: string
  x_m: number
  y_m: number
}

export const COURT_POINTS: CourtPoint[] = [
  { name: 'corner_tl', x_m: 0, y_m: 18 },
  { name: 'corner_tr', x_m: 9, y_m: 18 },
  { name: 'corner_bl', x_m: 0, y_m: 0 },
  { name: 'corner_br', x_m: 9, y_m: 0 },
  { name: 'attack_tl', x_m: 0, y_m: 12 },
  { name: 'attack_tr', x_m: 9, y_m: 12 },
  { name: 'attack_bl', x_m: 0, y_m: 6 },
  { name: 'attack_br', x_m: 9, y_m: 6 },
  { name: 'center_l', x_m: 0, y_m: 9 },
  { name: 'center_r', x_m: 9, y_m: 9 },
]

export const EXTENDED_COURT = { x_min: -4, x_max: 13, y_min: -8, y_max: 26 }

/** Map extended-court metres (x∈[-4,13], y∈[-8,26]) to canvas pixels (y flipped). */
export function extendedToCanvas(
  x_m: number,
  y_m: number,
  width: number,
  height: number,
): { x: number; y: number; scale: number } {
  const w = EXTENDED_COURT.x_max - EXTENDED_COURT.x_min
  const h = EXTENDED_COURT.y_max - EXTENDED_COURT.y_min
  const scale = Math.min(width / w, height / h)
  const ox = (width - w * scale) / 2
  const oy = (height - h * scale) / 2
  return { x: ox + (x_m - EXTENDED_COURT.x_min) * scale, y: oy + (EXTENDED_COURT.y_max - y_m) * scale, scale }
}

export const COURT_LINES: [number, number, number, number][] = [
  [0, 0, 9, 0],
  [0, 18, 9, 18],
  [0, 0, 0, 18],
  [9, 0, 9, 18],
  [0, 9, 9, 9],
  [0, 6, 9, 6],
  [0, 12, 9, 12],
]

/** Map court metres (x∈[0,9], y∈[0,18]) to canvas pixels, centred with the y axis flipped. */
export function courtToCanvas(
  x_m: number,
  y_m: number,
  width: number,
  height: number,
): { x: number; y: number; scale: number } {
  const scale = Math.min(width / COURT_WIDTH_M, height / COURT_LENGTH_M)
  const ox = (width - COURT_WIDTH_M * scale) / 2
  const oy = (height - COURT_LENGTH_M * scale) / 2
  return { x: ox + x_m * scale, y: oy + (COURT_LENGTH_M - y_m) * scale, scale }
}

/** Project an image pixel to court metres with a 3×3 homography (image → court). */
export function projectPoint(h: number[][], x: number, y: number): { x_m: number; y_m: number } {
  const w = h[2][0] * x + h[2][1] * y + h[2][2]
  return {
    x_m: (h[0][0] * x + h[0][1] * y + h[0][2]) / w,
    y_m: (h[1][0] * x + h[1][1] * y + h[1][2]) / w,
  }
}

/** Volleyball zone 1–6 in the player's own half, facing the net (mirrors cv/stats.py). */
export function courtZone(x_m: number, y_m: number): number {
  const near = y_m < NET_Y_M
  const x = near ? x_m : COURT_WIDTH_M - x_m
  const front = Math.abs(y_m - NET_Y_M) <= 3
  if (x > 6) return front ? 2 : 1
  if (x < 3) return front ? 4 : 5
  return front ? 3 : 6
}
