import { useQuery } from '@tanstack/react-query'

import { eventsApi, teamsApi, type Team } from '@/lib/api'

/** The teams of an event, the owner's first; other teams follow, for tracks given to them. */
export function useEventTeams(eventId: string): Team[] {
  const event = useQuery({ queryKey: ['event', eventId], queryFn: () => eventsApi.get(eventId) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const playing = [event.data?.team_a_id, event.data?.team_b_id]
  const rank = (team: Team) =>
    playing.includes(team.id) ? (team.is_mine ? 0 : 1 + playing.indexOf(team.id)) : 3
  return [...(teams.data ?? [])].sort((a, b) => rank(a) - rank(b))
}
