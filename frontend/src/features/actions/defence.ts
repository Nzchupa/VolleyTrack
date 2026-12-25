import type { CourtPlace, Fall, Held, IncomingHit } from '@/lib/api'

export const ROWS = ['back', 'centre', 'front'] as const
export const COLUMNS = ['left', 'middle', 'right'] as const

/** Fewer than this in one place may be chance. */
const ENOUGH = 3

export interface Cell {
  row: (typeof ROWS)[number]
  column: (typeof COLUMNS)[number]
  /** Corner nearest to the left end of the end line, in metres. */
  x: number
  y: number
  falls: number
  /** All balls from the other team that came here. */
  total: number
}

const third = (value: number) => Math.min(Math.max(Math.floor(value / 3), 0), 2)
const cellIndex = ({ x_m, y_m }: CourtPlace) => third(y_m) * 3 + third(x_m)

/** The own half in nine squares of 3 × 3 m: how many balls fell there, and of how many. */
export function cellsOf(falls: Fall[], held: Held[]): Cell[] {
  const cells = ROWS.flatMap((row, j) =>
    COLUMNS.map((column, i): Cell => ({
      row,
      column,
      x: 3 * i,
      y: 3 * j,
      falls: 0,
      total: 0,
    })),
  )
  for (const { at } of falls) {
    cells[cellIndex(at)].falls += 1
    cells[cellIndex(at)].total += 1
  }
  for (const { at } of held) {
    cells[cellIndex(at)].total += 1
  }
  return cells
}

/** Where most balls fell; null when there are few, or two places share the first rank. */
export function weakestCell(cells: Cell[]): Cell | null {
  const [first, second] = [...cells].sort((a, b) => b.falls - a.falls)
  return first.falls >= ENOUGH && first.falls > second.falls ? first : null
}

export const isServe = (hit: IncomingHit) => hit?.kind === 'serve' || hit?.kind === 'ace'

/** Nobody of the team was close; null when no player was seen. */
export function isEmpty(fall: Fall, near_m: number): boolean | null {
  return fall.players.length > 0 ? fall.players[0].away_m > near_m : null
}

export interface PlayerDefence {
  team_id: string
  number: number | null
  held: number
  near: number
  far: number
}

/** Per player: balls held, and balls that fell while this player was the closest. */
export function byPlayer(falls: Fall[], held: Held[], near_m: number): PlayerDefence[] {
  const players = new Map<string, PlayerDefence>()
  const of = ({ team_id, number }: Fall | Held) => {
    const key = `${team_id}:${number}`
    const found = players.get(key) ?? {
      team_id,
      number,
      held: 0,
      near: 0,
      far: 0,
    }
    players.set(key, found)
    return found
  }
  for (const item of held) {
    of(item).held += 1
  }
  for (const fall of falls) {
    const empty = isEmpty(fall, near_m)
    if (empty !== null) {
      of(fall)[empty ? 'far' : 'near'] += 1
    }
  }
  return [...players.values()]
}
