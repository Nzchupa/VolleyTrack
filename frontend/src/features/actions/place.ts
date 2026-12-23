import { COURT_WIDTH_M } from '@/lib/court'

/** Free zone shown left and right of the court. */
export const SIDE_M = 2

/** Keeps a place inside the picture, a ball far out is drawn at its edge. */
export function inside(
  place: { x_m: number; y_m: number },
  from: number,
  to: number,
): { x: number; y: number } {
  const edge = 0.4
  const clamp = (value: number, low: number, high: number) => Math.min(Math.max(value, low), high)
  return {
    x: clamp(place.x_m, -SIDE_M + edge, COURT_WIDTH_M + SIDE_M - edge),
    y: -clamp(place.y_m, from + edge, to - edge),
  }
}

/** Seconds before a touch at which the video starts, to see how it came about. */
const LEAD_S = 2

export const watchFrom = (moment: { t_s: number }) => Math.max(0, moment.t_s - LEAD_S)
