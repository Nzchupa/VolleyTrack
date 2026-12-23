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
