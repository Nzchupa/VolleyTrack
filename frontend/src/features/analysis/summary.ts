import type { PlayerActions, PlayerStats, RallyScore, StatsScope } from '@/lib/api'

import { reliability } from './scope'

/** The rallies of one set or one rally; all without a scope. */
export function ralliesIn(rallies: RallyScore[], scope: StatsScope): RallyScore[] {
  return rallies.filter(
    (rally) =>
      (!scope.set_no || rally.set_no === scope.set_no) &&
      (!scope.rally_id || rally.id === scope.rally_id),
  )
}

export interface Share {
  won: number
  of: number
}

export interface TeamSummary {
  points: number
  /** Rallies won while serving and while receiving, of those with a known server. */
  serve: Share
  receive: Share
  aces: number
  attackPoints: number
  blockPoints: number
  errors: number
  distanceM: number
  maxSpeedMps: number
}

/** What one team did, from the rallies, the actions and the movement of its players. */
export function teamSummary(
  teamId: string,
  rallies: RallyScore[],
  actions: PlayerActions[],
  players: PlayerStats[],
): TeamSummary {
  const played = rallies.filter((rally) => rally.point_team_id)
  const share = (part: RallyScore[]): Share => ({
    won: part.filter((rally) => rally.point_team_id === teamId).length,
    of: part.length,
  })
  const own = actions.filter((row) => row.team_id === teamId)
  const sum = (key: 'aces' | 'attack_points' | 'block_points' | 'errors') =>
    own.reduce((total, row) => total + row[key], 0)
  const team = players.filter((player) => player.team_id === teamId)
  return {
    points: share(played).won,
    serve: share(played.filter((rally) => rally.serving_team_id === teamId)),
    receive: share(
      played.filter((rally) => rally.serving_team_id && rally.serving_team_id !== teamId),
    ),
    aces: sum('aces'),
    attackPoints: sum('attack_points'),
    blockPoints: sum('block_points'),
    errors: sum('errors'),
    distanceM: team.reduce((total, player) => total + player.distance_m, 0),
    maxSpeedMps: Math.max(0, ...team.map((player) => player.max_speed_mps)),
  }
}

export interface LeadStep {
  rally: RallyScore
  points: [number, number]
  /** Points team A is ahead; negative when team B is. */
  lead: number
}

/** The score after every rally of a set that has a winner. */
export function leadSteps(rallies: RallyScore[], setNo: number): LeadStep[] {
  return rallies
    .filter((rally) => rally.set_no === setNo && rally.point_team_id && rally.points_after)
    .map((rally) => ({
      rally,
      points: rally.points_after!,
      lead: rally.points_after![0] - rally.points_after![1],
    }))
}

export interface Leader {
  teamId: string
  number: number
  value: number
  /** Numbers of the others with the same value. */
  tied: number[]
}

function best(rows: { teamId: string; number: number; value: number }[]): Leader | null {
  const value = Math.max(0, ...rows.map((row) => row.value))
  const top = rows.filter((row) => row.value === value)
  return value > 0 ? { ...top[0], tied: top.slice(1).map((row) => row.number) } : null
}

export type LeaderKey = 'points' | 'attacks' | 'distance' | 'speed'

/**
 * The best player per measure. Movement counts only for players who were really seen most of
 * the time: a guessed path must not win.
 * DE: Der beste Spieler je Wert. Bewegung zählt nur bei Spielern, die meist wirklich zu sehen
 * waren: ein geschätzter Weg darf nicht gewinnen.
 */
export function leaders(
  players: PlayerStats[],
  actions: PlayerActions[],
): Record<LeaderKey, Leader | null> {
  const tagged = (key: 'points' | 'attacks') =>
    best(
      actions.flatMap((row) =>
        row.number == null ? [] : [{ teamId: row.team_id, number: row.number, value: row[key] }],
      ),
    )
  const moved = (key: 'distance_m' | 'max_speed_mps') =>
    best(
      players.flatMap((player) =>
        player.number == null ||
        !player.team_id ||
        reliability(player.visible_s, player.estimated_s)?.level === 'poor'
          ? []
          : [{ teamId: player.team_id, number: player.number, value: player[key] }],
      ),
    )
  return {
    points: tagged('points'),
    attacks: tagged('attacks'),
    distance: moved('distance_m'),
    speed: moved('max_speed_mps'),
  }
}
