import { useEffect, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { eventsApi, teamsApi, type Event } from '@/lib/api'

const EMPTY = {
  kind: 'match',
  title: '',
  date: '',
  location: '',
  team_a_id: '',
  team_b_id: '',
}

interface EventDialogProps {
  open: boolean
  /** The event to edit; null creates a new one. */
  event: Event | null
  onClose: () => void
}

export function EventDialog({ open, event, onClose }: EventDialogProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [form, setForm] = useState(EMPTY)
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

  // Fill in once per opening: a background refetch must not undo what is being typed.
  // DE: Einmal je Öffnen füllen; ein Nachladen darf Eingaben nicht verwerfen.
  useEffect(() => {
    if (open) {
      setForm({
        kind: event?.kind ?? EMPTY.kind,
        title: event?.title ?? '',
        date: event?.date ?? '',
        location: event?.location ?? '',
        team_a_id: event?.team_a_id ?? '',
        team_b_id: event?.team_b_id ?? '',
      })
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, event?.id])

  const save = useMutation({
    mutationFn: (data: typeof EMPTY) => {
      const payload = {
        kind: data.kind,
        title: data.title,
        date: data.date || null,
        location: data.location || null,
        team_a_id: data.team_a_id || null,
        team_b_id: data.team_b_id || null,
      }
      return event ? eventsApi.update(event.id, payload) : eventsApi.create(payload)
    },
    onSuccess: () => {
      // The teams decide the score and the names in the statistics.
      // DE: Die Teams bestimmen Spielstand und Namen in der Statistik.
      for (const key of ['events', 'event', 'score', 'event-stats']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      toast.success(t('common.saved'))
      onClose()
    },
    onError: (error) => toast.error(error.message),
  })

  return (
  <Dialog open={open} onClose={onClose} title={event ? t('events.edit') : t('events.create')}>
    <form
      className="space-y-4"
      onSubmit={(submit) => {
        submit.preventDefault()
        save.mutate(form)
      }}
    >
      <div className="space-y-2">
        <Label>{t('events.kind')}</Label>
        <Select value={form.kind} onChange={(change) => setForm({ ...form, kind: change.target.value })}>
          <option value="match">{t('events.kindMatch')}</option>
          <option value="training">{t('events.kindTraining')}</option>
        </Select>
      </div>
      <div className="space-y-2">
        <Label htmlFor="event-title">{t('events.titleField')}</Label>
        <Input
          id="event-title"
          value={form.title}
          onChange={(change) => setForm({ ...form, title: change.target.value })}
          required
        />
      </div>
      <div className="grid grid-cols-2 gap-4">
        <div className="space-y-2">
          <Label>{t('events.date')}</Label>
          <Input
            type="date"
            value={form.date}
            onChange={(change) => setForm({ ...form, date: change.target.value })}
          />
        </div>
        <div className="space-y-2">
          <Label>{t('events.location')}</Label>
          <Input
            value={form.location}
            onChange={(change) => setForm({ ...form, location: change.target.value })}
          />
        </div>
      </div>
      <div className="grid grid-cols-2 gap-4">
        <div className="space-y-2">
          <Label>{t('events.teamA')}</Label>
          <Select value={form.team_a_id} onChange={(change) => setForm({ ...form, team_a_id: change.target.value })}>
            <option value="">{t('events.noTeam')}</option>
            {teams.data?.map((team) => (
              <option key={team.id} value={team.id}>
                {team.name}
              </option>
            ))}
          </Select>
        </div>
        <div className="space-y-2">
          <Label>{t('events.teamB')}</Label>
          <Select value={form.team_b_id} onChange={(change) => setForm({ ...form, team_b_id: change.target.value })}>
            <option value="">{t('events.noTeam')}</option>
            {teams.data?.map((team) => (
              <option key={team.id} value={team.id}>
                {team.name}
              </option>
            ))}
          </Select>
        </div>
      </div>
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onClose}>
          {t('common.cancel')}
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {t('common.save')}
        </Button>
      </div>
    </form>
  </Dialog>
  )
}
