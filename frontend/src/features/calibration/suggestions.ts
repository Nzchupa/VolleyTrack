/**
 * Players the program found on a frame, offered to the owner (SPEC §5.6d).
 * DE: Vom Programm im Frame gefundene Spieler, dem Besitzer angeboten.
 */
import type { StarterSuggestion } from '@/lib/api'

import type { ResolvedAnchor } from './anchors'

// Feet of a click and of a found player this close on the court are the same person.
// DE: Klick und gefundener Spieler so nah auf dem Feld sind dieselbe Person.
export const SAME_PLAYER_M = 1
const MAX_CHOICES = 8

type ToCourt = (x_px: number, y_px: number) => { x_m: number; y_m: number }

/** A found player who is not marked yet, with the team of the side they stand on. */
export interface OpenSuggestion extends StarterSuggestion {
  key: string
  teamId: string | null
}

export function suggestionKey(player: StarterSuggestion): string {
  return `${Math.round(player.x_px)}:${Math.round(player.y_px)}`
}

/**
 * Pairs marked players with found ones, closest first. What stays unpaired is open;
 * `hints` holds the number read on a marked player who has none yet, `sureHints` those of them
 * that may be taken without a look at each.
 */
export function matchSuggestions(
  found: StarterSuggestion[],
  anchors: ResolvedAnchor[],
  toCourt: ToCourt,
  sideTeams: { near: string | null; far: string | null },
): {
  open: OpenSuggestion[]
  hints: Record<string, number>
  sureHints: Record<string, number>
} {
  const pairs = found
    .flatMap((player) => {
      const at = toCourt(player.x_px, player.y_px)
      return anchors.map((anchor) => {
        const to = toCourt(anchor.x_px, anchor.y_px)
        return { player, anchor, distance: Math.hypot(at.x_m - to.x_m, at.y_m - to.y_m) }
      })
    })
    .filter((pair) => pair.distance <= SAME_PLAYER_M)
    .sort((a, b) => a.distance - b.distance)
  const marked = new Set<StarterSuggestion>()
  const paired = new Set<string>()
  const hints: Record<string, number> = {}
  const sureHints: Record<string, number> = {}
  for (const { player, anchor } of pairs) {
    if (marked.has(player) || paired.has(anchor.key)) continue
    marked.add(player)
    paired.add(anchor.key)
    if (player.number !== null && !anchor.number) {
      hints[anchor.key] = player.number
      if (player.sure) sureHints[anchor.key] = player.number
    }
  }

  // A number already given to somebody of that team is not offered a second time.
  // DE: Eine im Team schon vergebene Nummer wird nicht noch einmal angeboten.
  const taken = takenNumbers(anchors)
  for (const anchor of anchors) {
    if (taken.has(`${anchor.effectiveTeamId ?? anchor.side}:${hints[anchor.key]}`)) {
      delete hints[anchor.key]
      delete sureHints[anchor.key]
    }
  }
  const open = found
    .filter((player) => !marked.has(player))
    .map((player) => {
      const teamId = sideTeams[player.side]
      const used = taken.has(`${teamId ?? player.side}:${player.number}`)
      return {
        ...player,
        key: suggestionKey(player),
        teamId,
        number: used ? null : player.number,
        sure: player.sure && !used,
      }
    })
  return { open, hints, sureHints }
}

function takenNumbers(anchors: ResolvedAnchor[]): Set<string> {
  return new Set(
    anchors.filter((a) => a.number).map((a) => `${a.effectiveTeamId ?? a.side}:${Number(a.number)}`),
  )
}

/** Numbers of the team from earlier lineups that nobody on this frame has yet. */
export function numberChoices(
  known: Record<string, number[]> | undefined,
  teamId: string | null,
  anchors: ResolvedAnchor[],
  open: OpenSuggestion[],
): number[] {
  if (!teamId) return []
  const taken = takenNumbers(anchors)
  const read = new Set(open.filter((p) => p.teamId === teamId).map((p) => p.number))
  return (known?.[teamId] ?? [])
    .filter((number) => !taken.has(`${teamId}:${number}`) && !read.has(number))
    .slice(0, MAX_CHOICES)
}
