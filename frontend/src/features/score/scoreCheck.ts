import type { ScorePlace, SetCheck } from '@/lib/api'

const sum = (pair: [number, number]) => pair[0] + pair[1]

/** Points that differ from the real score, in both directions. */
export function pointsOff(sets: SetCheck[]): number {
  return sets.reduce((total, set) => total + sum(set.missing) + sum(set.surplus), 0)
}

export type ScoreRow = [string, string]

/**
 * Typed rows as numbers. Empty rows at the end do not count; null when a row before them is
 * not complete.
 * DE: Eingetippte Zeilen als Zahlen; leere am Ende zählen nicht, null bei unvollständigen.
 */
export function readScore(rows: ScoreRow[]): [number, number][] | null {
  const filled = rows.map((row) => row.map((value) => value.trim()))
  while (filled.at(-1)?.every((value) => value === '')) {
    filled.pop()
  }
  if (filled.some((row) => row.some((value) => !/^\d{1,2}$/.test(value)))) {
    return null
  }
  return filled.map(([a, b]) => [Number(a), Number(b)])
}

export interface ListedPlace {
  setNo: number
  place: ScorePlace
}

/** Per set the likeliest places first: about two for every point that is off, then the rest. */
export function listPlaces(sets: SetCheck[], skipped: string[]) {
  const first: ListedPlace[] = []
  const rest: ListedPlace[] = []
  for (const set of sets) {
    const wanted = 2 * (sum(set.missing) + sum(set.surplus)) + 1
    set.places
      .filter((place) => !skipped.includes(place.id))
      .forEach((place, index) => (index < wanted ? first : rest).push({ setNo: set.set_no, place }))
  }
  return { first, rest }
}
