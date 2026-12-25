import type { CourtRally } from '@/lib/api'

/** Fewer rallies than this: chance decides more than the player does. */
export const FEW_RALLIES = 10

const WHOLE_SIX = 6

export interface Tally {
  won: number
  lost: number
}

const count = ({ won, lost }: Tally) => won + lost
export const balance = ({ won, lost }: Tally) => won - lost
export const wonShare = (tally: Tally) => (count(tally) > 0 ? tally.won / count(tally) : null)

/** Rallies whose winner is known; the others say nothing about anybody. */
export const decided = (rallies: CourtRally[]) => rallies.filter((rally) => rally.point_team_id)

export function tallyOf(rallies: CourtRally[], teamId: string): Tally {
  const won = rallies.filter((rally) => rally.point_team_id === teamId).length
  return { won, lost: rallies.length - won }
}

export interface OnCourt {
  numbers: number[]
  /** Rallies with all of them on the court, in the order of the match. */
  rallies: CourtRally[]
  on: Tally
}

export interface PlayerPlusMinus extends OnCourt {
  /** Rallies without the player; only those whose whole lineup is known. */
  off: Tally
}

/** Points won and lost with and without every player of a team. */
export function playersOf(all: CourtRally[], teamId: string): PlayerPlusMinus[] {
  const rallies = decided(all)
  const whole = rallies.filter((rally) => rally.lineups[teamId].full)
  return groupsOf(rallies, teamId, 1).map((player) => ({
    ...player,
    off: tallyOf(
      whole.filter((rally) => !rally.lineups[teamId].numbers.includes(player.numbers[0])),
      teamId,
    ),
  }))
}

/** Every group of ``size`` players that was on the court together, with its rallies. */
export function groupsOf(all: CourtRally[], teamId: string, size: number): OnCourt[] {
  const groups = new Map<string, { numbers: number[]; rallies: CourtRally[] }>()
  for (const rally of decided(all)) {
    for (const numbers of choose(rally.lineups[teamId].numbers, size)) {
      const key = numbers.join()
      const group = groups.get(key) ?? { numbers, rallies: [] }
      group.rallies.push(rally)
      groups.set(key, group)
    }
  }
  return [...groups.values()].map((group) => ({ ...group, on: tallyOf(group.rallies, teamId) }))
}

/**
 * Groups with enough rallies, the largest share of won ones first; then the more proven one.
 * Somebody who never left the court adds nothing to a pair: it would only repeat the numbers of
 * the partner. So the others must have played enough rallies without each of the group. A whole
 * six is a lineup of its own and always counts.
 * DE: Gruppen mit genug Ballwechseln, bester Anteil zuerst. Wer nie vom Feld ging, sagt in einem
 * Paar nichts: es wiederholt nur die Zahlen des Partners. Darum müssen die anderen auch ohne
 * jeden Einzelnen genug gespielt haben. Eine ganze Sechs zählt immer.
 */
export function bestGroups(all: CourtRally[], teamId: string, size: number): OnCourt[] {
  const whole = decided(all)
    .filter((rally) => rally.lineups[teamId].full)
    .map((rally) => rally.lineups[teamId].numbers)
  const matters = (member: number, group: number[]) =>
    whole.filter(
      (numbers) =>
        !numbers.includes(member) &&
        group.every((number) => number === member || numbers.includes(number)),
    ).length >= FEW_RALLIES
  return groupsOf(all, teamId, size)
    .filter(({ on }) => count(on) >= FEW_RALLIES)
    .filter(
      ({ numbers }) => size === WHOLE_SIX || numbers.every((number) => matters(number, numbers)),
    )
    .sort((a, b) => wonShare(b.on)! - wonShare(a.on)! || count(b.on) - count(a.on))
}

function choose(items: number[], size: number): number[][] {
  if (size === 0) {
    return [[]]
  }
  return items.flatMap((item, index) =>
    choose(items.slice(index + 1), size - 1).map((rest) => [item, ...rest]),
  )
}
