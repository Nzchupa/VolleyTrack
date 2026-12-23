/** Stops of the heatmap scale (docs/DESIGN.md §1), transparent at zero. */
export const HEAT_TOKENS = ['--heat-1', '--heat-2', '--heat-3', '--heat-4']

const MAX_ALPHA = 0.9

type Rgba = [number, number, number, number]

function parseHex(color: string): [number, number, number] {
  const value = parseInt(color.replace('#', ''), 16)
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255]
}

/**
 * Colour of a cell with value 0–1 as RGBA bytes. The first step only fades in, so places a
 * player merely passed stay faint instead of painting the whole court.
 * DE: Farbe einer Zelle (0–1) als RGBA. Die erste Stufe blendet nur ein, damit kaum
 * betretene Stellen blass bleiben.
 */
export function heatColor(value: number, stops: string[]): Rgba {
  const colors = stops.map(parseHex)
  const position = Math.min(1, Math.max(0, value)) * colors.length
  const step = Math.min(colors.length - 1, Math.floor(position))
  const mix = position - step
  const to = colors[step]
  const from = step === 0 ? to : colors[step - 1]
  const [r, g, b] = to.map((channel, i) => Math.round(from[i] + (channel - from[i]) * mix))
  const alpha = MAX_ALPHA * Math.min(1, position)
  return [r, g, b, Math.round(alpha * 255)]
}
