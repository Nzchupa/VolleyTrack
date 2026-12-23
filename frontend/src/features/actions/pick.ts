import type { Team } from '@/lib/api'

interface OfPlayer {
  team_id: string
  number: number | null
}

/** The teams that did something, and what the chosen team and player did. */
export function pick<Item extends OfPlayer>(
  items: Item[],
  teams: Team[],
  chosenTeam: string,
  chosenNumber: string,
) {
  const active = teams.filter((team) => items.some((item) => item.team_id === team.id))
  const teamId = active.some((team) => team.id === chosenTeam) ? chosenTeam : (active[0]?.id ?? '')
  const ofTeam = items.filter((item) => item.team_id === teamId)
  const numbers = [...new Set(ofTeam.flatMap((item) => item.number ?? []))].sort((a, b) => a - b)
  // A player of the other team or set may still be chosen (DE: evtl. noch vom anderen Team).
  const number = numbers.includes(Number(chosenNumber)) ? chosenNumber : ''
  return {
    active,
    teamId,
    numbers,
    number,
    shown: number ? ofTeam.filter((item) => item.number === Number(number)) : ofTeam,
  }
}
