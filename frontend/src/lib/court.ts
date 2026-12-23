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

interface Area {
  x_min: number
  x_max: number
  y_min: number
  y_max: number
}

interface CanvasPoint {
  x: number
  y: number
  scale: number
}

export const EXTENDED_COURT: Area = { x_min: -4, x_max: 13, y_min: -8, y_max: 26 }

// The minimap keeps some free zone in view: servers stand behind the end line.
// DE: Die Minikarte zeigt etwas Freizone: Aufschläger stehen hinter der Grundlinie.
export const MINIMAP_AREA: Area = { x_min: -2, x_max: 11, y_min: -3, y_max: 21 }

function areaToCanvas(
  area: Area,
  x_m: number,
  y_m: number,
  width: number,
  height: number,
): CanvasPoint {
  const w = area.x_max - area.x_min
  const h = area.y_max - area.y_min
  const scale = Math.min(width / w, height / h)
  const ox = (width - w * scale) / 2
  const oy = (height - h * scale) / 2
  return { x: ox + (x_m - area.x_min) * scale, y: oy + (area.y_max - y_m) * scale, scale }
}

/** Map extended-court metres (x∈[-4,13], y∈[-8,26]) to canvas pixels (y flipped). */
export function extendedToCanvas(
  x_m: number,
  y_m: number,
  width: number,
  height: number,
): CanvasPoint {
  return areaToCanvas(EXTENDED_COURT, x_m, y_m, width, height)
}

/** Map court metres to minimap pixels (y flipped). */
export function minimapToCanvas(
  x_m: number,
  y_m: number,
  width: number,
  height: number,
): CanvasPoint {
  return areaToCanvas(MINIMAP_AREA, x_m, y_m, width, height)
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

/** Lens distortion, one number (mirrors backend cv/lens.py): negative = barrel. */
export interface Lens {
  strength: number
  width: number
  height: number
}

function straighten(lens: Lens, x: number, y: number): [number, number] {
  const cx = lens.width / 2
  const cy = lens.height / 2
  const r2 = ((x - cx) ** 2 + (y - cy) ** 2) / (cx ** 2 + cy ** 2)
  const scale = 1 / Math.max(1 + lens.strength * r2, 0.05)
  return [cx + (x - cx) * scale, cy + (y - cy) * scale]
}

/** Project an image pixel to court metres: lens correction, then a 3×3 homography. */
export function projectPoint(
  { homography: h, lens }: { homography: number[][]; lens?: Lens | null },
  x_px: number,
  y_px: number,
): { x_m: number; y_m: number } {
  const [x, y] = lens ? straighten(lens, x_px, y_px) : [x_px, y_px]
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
