/** Typed API client for the VolleyTrack backend. */

const BASE = '/api'

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  })
  if (!response.ok) {
    const body = await response.text()
    throw new ApiError(response.status, body || response.statusText)
  }
  if (response.status === 204) {
    return undefined as T
  }
  return response.json() as Promise<T>
}

export interface Team {
  id: string
  name: string
  color_primary: string
  color_libero: string | null
  is_mine: boolean
}

export interface Player {
  id: string
  team_id: string
  number: number
}

export interface Event {
  id: string
  kind: string
  title: string
  date: string | null
  location: string | null
  team_a_id: string | null
  team_b_id: string | null
  notes: string | null
}

export interface TeamInput {
  name: string
  color_primary?: string
  color_libero?: string | null
  is_mine?: boolean
}

export interface EventInput {
  kind: string
  title: string
  date?: string | null
  location?: string | null
  team_a_id?: string | null
  team_b_id?: string | null
  notes?: string | null
}

export const teamsApi = {
  list: () => request<Team[]>('/teams'),
  create: (data: TeamInput) => request<Team>('/teams', { method: 'POST', body: JSON.stringify(data) }),
  update: (id: string, data: Partial<TeamInput>) =>
    request<Team>(`/teams/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  remove: (id: string) => request<void>(`/teams/${id}`, { method: 'DELETE' }),
}

export const playersApi = {
  list: (teamId: string) => request<Player[]>(`/teams/${teamId}/players`),
  create: (teamId: string, number: number) =>
    request<Player>(`/teams/${teamId}/players`, { method: 'POST', body: JSON.stringify({ number }) }),
  remove: (id: string) => request<void>(`/players/${id}`, { method: 'DELETE' }),
}

export const eventsApi = {
  list: (params: { kind?: string; q?: string } = {}) => {
    const query = new URLSearchParams()
    if (params.kind) query.set('kind', params.kind)
    if (params.q) query.set('q', params.q)
    const qs = query.toString()
    return request<Event[]>(`/events${qs ? `?${qs}` : ''}`)
  },
  create: (data: EventInput) => request<Event>('/events', { method: 'POST', body: JSON.stringify(data) }),
  update: (id: string, data: Partial<EventInput>) =>
    request<Event>(`/events/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  remove: (id: string) => request<void>(`/events/${id}`, { method: 'DELETE' }),
}
