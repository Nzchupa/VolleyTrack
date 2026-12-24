import {
  attacksOf,
  bySituation,
  FEW,
  isServe,
  mostOf,
  netSide,
  pairsOf,
  summariseAttacks,
  type Most,
  type NetSide,
} from '@/features/actions/attacks'
import { summarise, type ReceptionSummary } from '@/features/actions/receptions'
import type { Reception, ScoutEvent, Shot, Won } from '@/lib/api'
import { courtZone, NET_Y_M } from '@/lib/court'

/** Shares are only put into words from this many cases on. */
export const ENOUGH = 10

export interface Weakest {
  value: number
  average: number
  rated: number
}

export interface Findings {
  attacker: (Most<number> & { efficiency: number }) | null
  attackZone: Most<number> | null
  attackSide: Most<NetSide> | null
  passes: { good: number; bad: number } | null
  pair: { setter: number; attacker: number; count: number } | null
  serveZone: Most<number> | null
  receiver: Weakest | null
  receiveZone: Weakest | null
  serve: Won | null
  receive: Won | null
}

/** Zone of the own half the serve was received in; null without a place. */
export function receptionZone({ from }: Reception): number | null {
  return from && courtZone(from.x_m, Math.min(from.y_m, NET_Y_M - 0.01))
}

/** Receptions by player or zone, those without one left out. */
export function groupReceptions(
  receptions: Reception[],
  keyOf: (item: Reception) => number | null,
): Map<number, ReceptionSummary> {
  const groups = new Map<number, Reception[]>()
  for (const item of receptions) {
    const key = keyOf(item)
    if (key !== null) {
      groups.set(key, [...(groups.get(key) ?? []), item])
    }
  }
  return new Map([...groups].map(([key, items]) => [key, summarise(items)]))
}

/** The lowest average of those with enough rated receptions, if there is one to compare with. */
function weakest(groups: Map<number, ReceptionSummary>): Weakest | null {
  const [first, second] = [...groups]
    .filter(([, group]) => group.rated >= FEW)
    .map(([value, { average, rated }]) => ({ value, average: average!, rated }))
    .sort((a, b) => a.average - b.average)
  return first && second && first.average < second.average ? first : null
}

const enough = <Value>(most: Most<Value> | null) => (most && most.of >= ENOUGH ? most : null)

export function addUp(parts: Won[]): Won {
  return parts.reduce((sum, { won, of }) => ({ won: sum.won + won, of: sum.of + of }), {
    won: 0,
    of: 0,
  })
}

/**
 * What stands out in how a team plays. Anything resting on too few cases, or without a clear
 * first place, is left out rather than guessed.
 * DE: Was am Spiel eines Teams auffällt. Was auf zu wenigen Fällen beruht oder keinen klaren
 * ersten Platz hat, fehlt lieber, als geraten zu werden.
 */
export function findingsOf(events: ScoutEvent[]): Findings {
  const shots = events.flatMap((event) => event.shots)
  const receptions = events.flatMap((event) => event.receptions)
  const attacks = attacksOf(shots)
  const serves = shots.filter(isServe)
  const top = enough(mostOf(attacks.map((shot) => shot.number)))
  const { goodPass, badPass } = bySituation(attacks)
  const [pair, next] = pairsOf(attacks).filter(
    ({ setter, attacker }) => setter !== null && attacker !== null,
  )
  const won = (key: 'serve' | 'receive') => {
    const sum = addUp(events.map((event) => event[key]))
    return sum.of >= ENOUGH ? sum : null
  }
  const zones = (of: Shot[]) => enough(mostOf(of.map((shot) => shot.zone)))
  return {
    attacker: top && {
      ...top,
      efficiency: summariseAttacks(attacks.filter((shot) => shot.number === top.value))
        .efficiency!,
    },
    attackZone: zones(attacks),
    attackSide: enough(mostOf(attacks.map(netSide))),
    passes:
      goodPass.total >= FEW && badPass.total >= FEW
        ? { good: goodPass.efficiency!, bad: badPass.efficiency! }
        : null,
    pair:
      pair && pair.total >= FEW && pair.total > (next?.total ?? 0)
        ? { setter: pair.setter!, attacker: pair.attacker!, count: pair.total }
        : null,
    serveZone: zones(serves),
    receiver: weakest(groupReceptions(receptions, (item) => item.number)),
    receiveZone: weakest(groupReceptions(receptions, receptionZone)),
    serve: won('serve'),
    receive: won('receive'),
  }
}
