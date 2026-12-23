import { COURT_LENGTH_M, COURT_LINES, COURT_WIDTH_M, NET_Y_M } from './court'

/** Current value of a design token; canvases cannot use CSS variables directly. */
export function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim()
}

/** Relative luminance (0–1) of a #rrggbb colour; 0.5 for anything else. */
function luminance(color: string): number {
  const match = /^#([0-9a-f]{6})$/i.exec(color)
  if (!match) {
    return 0.5
  }
  const value = parseInt(match[1], 16)
  const [r, g, b] = [(value >> 16) & 255, (value >> 8) & 255, value & 255].map((c) => {
    const s = c / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** Text colour readable on ``fill``: the darker or lighter of the theme's text/background. */
export function readableOn(fill: string): string {
  const text = cssVar('--text')
  const bg = cssVar('--bg')
  const [dark, light] = luminance(text) < luminance(bg) ? [text, bg] : [bg, text]
  return luminance(fill) > 0.35 ? dark : light
}

function contrast(a: string, b: string): number {
  const [dark, light] = [luminance(a), luminance(b)].sort((x, y) => x - y)
  return (light + 0.05) / (dark + 0.05)
}

function apart(a: string, b: string): number {
  const channels = (color: string) => [1, 3, 5].map((at) => parseInt(color.slice(at, at + 2), 16))
  const other = channels(b)
  return Math.hypot(...channels(a).map((value, index) => value - other[index]))
}

/**
 * Colours of two teams in a chart: the jerseys, so that they match the video and the tables.
 * Black on a black page or two teams in the same colour would not show, then the chart
 * colours are used for both.
 * DE: Farben zweier Teams im Diagramm: die Trikots, passend zu Video und Tabellen. Schwarz auf
 * Schwarz oder zweimal dieselbe Farbe sähe man nicht, dann gelten die Diagrammfarben.
 */
export function teamSeriesColors(a?: string, b?: string): [string, string] {
  const surface = cssVar('--surface')
  const hex = /^#[0-9a-f]{6}$/i
  const usable = (color?: string): color is string =>
    !!color && hex.test(color) && contrast(color, surface) >= 3
  return usable(a) && usable(b) && apart(a, b) >= 100
    ? [a, b]
    : ['var(--chart-1)', 'var(--chart-3)']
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
