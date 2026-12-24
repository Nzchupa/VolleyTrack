import type { Shot } from '@/lib/api'

/** Fewer attacks than this: a share says little and is shown muted. */
export const FEW = 5

export const isServe = (shot: Shot) => shot.kind === 'serve' || shot.kind === 'ace'
export const attacksOf = (shots: Shot[]) => shots.filter((shot) => !isServe(shot))

export interface AttackSummary {
  total: number
  points: number
  errors: number
  blocked: number
  /** (points − errors − blocked) / all; null without attacks. */
  efficiency: number | null
}

export function summariseAttacks(shots: Shot[]): AttackSummary {
  const count = (result: Shot['result']) => shots.filter((shot) => shot.result === result).length
  const [points, errors, blocked] = [count('point'), count('error'), count('blocked')]
  return {
    total: shots.length,
    points,
    errors,
    blocked,
    efficiency: shots.length ? (points - errors - blocked) / shots.length : null,
  }
}

export const SITUATIONS = ['reception', 'goodPass', 'badPass', 'counter'] as const
export type Situation = (typeof SITUATIONS)[number]

/** The attacks by how they came about; the two passes are part of "reception". */
export function bySituation(attacks: Shot[]): Record<Situation, AttackSummary> {
  const after = attacks.filter((shot) => shot.phase === 'reception')
  const rated = after.filter((shot) => shot.pass_quality !== null)
  return {
    reception: summariseAttacks(after),
    goodPass: summariseAttacks(rated.filter((shot) => shot.pass_quality! >= 2)),
    badPass: summariseAttacks(rated.filter((shot) => shot.pass_quality! < 2)),
    counter: summariseAttacks(attacks.filter((shot) => shot.phase === 'counter')),
  }
}

export interface Pair extends AttackSummary {
  key: string
  teamId: string
  setter: number | null
  attacker: number | null
  shots: Shot[]
}

/** Who sets for whom, most used pair first. */
export function pairsOf(attacks: Shot[]): Pair[] {
  const groups = new Map<string, Shot[]>()
  for (const shot of attacks) {
    if (shot.setter) {
      const key = `${shot.team_id}:${shot.setter.number}:${shot.number}`
      groups.set(key, [...(groups.get(key) ?? []), shot])
    }
  }
  return [...groups]
    .map(([key, shots]) => ({
      ...summariseAttacks(shots),
      key,
      teamId: shots[0].team_id,
      setter: shots[0].setter!.number,
      attacker: shots[0].number,
      shots,
    }))
    .sort((a, b) => b.total - a.total)
}

/** Third of the net the attack came from, as the attacker sees it. */
export type NetSide = 'left' | 'middle' | 'right'

export const netSide = (shot: Shot): NetSide | null =>
  shot.from && (shot.from.x_m < 3 ? 'left' : shot.from.x_m > 6 ? 'right' : 'middle')

export interface Most<Value> {
  value: Value
  count: number
  of: number
}

/** The most frequent value, null when nothing or two values share the first place. */
export function mostOf<Value>(values: (Value | null)[]): Most<Value> | null {
  const known = values.filter((value) => value !== null)
  const counts = new Map<Value, number>()
  for (const value of known) {
    counts.set(value, (counts.get(value) ?? 0) + 1)
  }
  const [first, second] = [...counts].sort((a, b) => b[1] - a[1])
  if (!first || first[1] === second?.[1]) {
    return null
  }
  return { value: first[0], count: first[1], of: known.length }
}
