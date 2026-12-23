import { COURT_LENGTH_M, COURT_LINES, COURT_WIDTH_M, NET_Y_M } from './court'

/** Current value of a design token; canvases cannot use CSS variables directly. */
export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

type ToCanvas = (
  x_m: number,
  y_m: number,
  width: number,
  height: number,
) => { x: number; y: number }

/** Free zone and floor of the court, below everything else. */
export function drawFloor(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  toCanvas: ToCanvas,
) {
  ctx.fillStyle = cssVar('--court-free-zone')
  ctx.fillRect(0, 0, width, height)
  const topLeft = toCanvas(0, COURT_LENGTH_M, width, height)
  const bottomRight = toCanvas(COURT_WIDTH_M, 0, width, height)
  ctx.fillStyle = cssVar('--court-floor')
  ctx.fillRect(topLeft.x, topLeft.y, bottomRight.x - topLeft.x, bottomRight.y - topLeft.y)
}

/** Court lines, and the net thicker than the lines so the two halves are told apart. */
export function drawLines(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  toCanvas: ToCanvas,
) {
  const line = (x1: number, y1: number, x2: number, y2: number) => {
    const a = toCanvas(x1, y1, width, height)
    const b = toCanvas(x2, y2, width, height)
    ctx.beginPath()
    ctx.moveTo(a.x, a.y)
    ctx.lineTo(b.x, b.y)
    ctx.stroke()
  }
  ctx.strokeStyle = cssVar('--court-line')
  ctx.lineWidth = 1
  for (const [x1, y1, x2, y2] of COURT_LINES) {
    line(x1, y1, x2, y2)
  }
  ctx.strokeStyle = cssVar('--court-net')
  ctx.lineWidth = 4
  line(0, NET_Y_M, COURT_WIDTH_M, NET_Y_M)
}
