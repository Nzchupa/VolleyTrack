import type { Event } from '@/lib/api'

/** Fields of the event dialogs; empty text means "not set". */
export interface EventForm {
  kind: string
  title: string
  date: string
  location: string
  team_a_id: string
  team_b_id: string
}

/** Today as an ISO day by this computer's clock. */
export function today(): string {
  const now = new Date()
  const two = (value: number) => String(value).padStart(2, '0')
  return `${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())}`
}

export function toForm(event: Event | null): EventForm {
  return {
    kind: event?.kind ?? 'match',
    title: event?.title ?? '',
    date: event?.date ?? '',
    location: event?.location ?? '',
    team_a_id: event?.team_a_id ?? '',
    team_b_id: event?.team_b_id ?? '',
  }
}

export function toPayload(form: EventForm) {
  return {
    kind: form.kind,
    title: form.title.trim(),
    date: form.date || null,
    location: form.location || null,
    team_a_id: form.team_a_id || null,
    team_b_id: form.team_b_id || null,
  }
}
