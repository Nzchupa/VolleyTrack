import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { ErrorState } from '@/components/ErrorState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { eventsApi, teamsApi, type Event } from '@/lib/api'

interface EventForm {
  kind: string
  title: string
  date: string
  location: string
  team_a_id: string
  team_b_id: string
}

const EMPTY: EventForm = {
  kind: 'match',
  title: '',
  date: '',
  location: '',
  team_a_id: '',
  team_b_id: '',
}

export default function EventsPage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<Event | null>(null)
  const [form, setForm] = useState<EventForm>(EMPTY)
  const [kindFilter, setKindFilter] = useState('')
  const [search, setSearch] = useState('')

  const events = useQuery({
    queryKey: ['events', kindFilter, search],
    queryFn: () => eventsApi.list({ kind: kindFilter || undefined, q: search || undefined }),
  })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

  const save = useMutation({
    mutationFn: (data: EventForm) => {
      const payload = {
        kind: data.kind,
        title: data.title,
        date: data.date || null,
        location: data.location || null,
        team_a_id: data.team_a_id || null,
        team_b_id: data.team_b_id || null,
      }
      return editing ? eventsApi.update(editing.id, payload) : eventsApi.create(payload)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['events'] })
      toast.success(t('common.saved'))
      close()
    },
    onError: (error) => toast.error(error.message),
  })

  const remove = useMutation({
    mutationFn: (id: string) => eventsApi.remove(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['events'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      toast.success(t('common.deleted'))
    },
    onError: (error) => toast.error(error.message),
  })

  function close() {
    setOpen(false)
    setEditing(null)
    setForm(EMPTY)
  }

  function openCreate() {
    setEditing(null)
    setForm(EMPTY)
    setOpen(true)
  }

  function openEdit(event: Event) {
    setEditing(event)
    setForm({
      kind: event.kind,
      title: event.title,
      date: event.date ?? '',
      location: event.location ?? '',
      team_a_id: event.team_a_id ?? '',
      team_b_id: event.team_b_id ?? '',
    })
    setOpen(true)
  }

  const teamName = (id: string | null) =>
    id ? (teams.data?.find((team) => team.id === id)?.name ?? '—') : ''

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-bold md:text-3xl">{t('pages.events.title')}</h1>
        <Button onClick={openCreate}>
          <Plus size={16} />
          {t('pages.events.action')}
        </Button>
      </div>

      <div className="mt-4 flex flex-wrap gap-2">
        <Select
          className="w-40"
          value={kindFilter}
          onChange={(event) => setKindFilter(event.target.value)}
        >
          <option value="">{t('events.allKinds')}</option>
          <option value="match">{t('events.kindMatch')}</option>
          <option value="training">{t('events.kindTraining')}</option>
        </Select>
        <Input
          className="w-56"
          placeholder={t('events.search')}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>

      {events.isPending ? (
        <p className="mt-6 text-muted-foreground">{t('common.loading')}</p>
      ) : events.data && events.data.length > 0 ? (
        <div className="mt-4 space-y-2">
          {events.data.map((event) => (
            <Card key={event.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 sm:flex-nowrap">
              <div className="order-1 mr-auto shrink-0 text-sm text-muted-foreground sm:order-none sm:mr-0 sm:w-24">{event.date ?? '—'}</div>
              <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
                <Link to={`/events/${event.id}`} className="block break-words font-semibold hover:underline sm:truncate">
                  {event.title}
                </Link>
                <div className="break-words text-sm text-muted-foreground sm:truncate">
                  {event.location ?? ''}
                  {event.location && (event.team_a_id || event.team_b_id) ? ' · ' : ''}
                  {[teamName(event.team_a_id), teamName(event.team_b_id)].filter(Boolean).join(' — ')}
                </div>
              </div>
              <Badge className="order-1 sm:order-none" variant={event.kind === 'match' ? 'default' : 'secondary'}>
                {event.kind === 'match' ? t('events.kindMatch') : t('events.kindTraining')}
              </Badge>
              <button type="button" onClick={() => openEdit(event)} className="order-1 rounded-md p-2 hover:bg-accent sm:order-none" aria-label={t('common.edit')}>
                <Pencil size={16} />
              </button>
              <button type="button" onClick={() => window.confirm(t('confirm.deleteEvent')) && remove.mutate(event.id)} className="order-1 rounded-md p-2 hover:bg-accent sm:order-none" aria-label={t('common.delete')}>
                <Trash2 size={16} />
              </button>
            </Card>
          ))}
        </div>
      ) : events.isError ? (
        <ErrorState error={events.error} onRetry={() => void events.refetch()} />
      ) : (
        <div className="mt-6 flex items-center justify-center rounded-lg border border-dashed border-border p-10 text-center">
          <p className="text-muted-foreground">{t('pages.events.empty')}</p>
        </div>
      )}

      <Dialog open={open} onClose={close} title={editing ? t('events.edit') : t('events.create')}>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            save.mutate(form)
          }}
        >
          <div className="space-y-2">
            <Label>{t('events.kind')}</Label>
            <Select value={form.kind} onChange={(event) => setForm({ ...form, kind: event.target.value })}>
              <option value="match">{t('events.kindMatch')}</option>
              <option value="training">{t('events.kindTraining')}</option>
            </Select>
          </div>
          <div className="space-y-2">
            <Label htmlFor="event-title">{t('events.titleField')}</Label>
            <Input
              id="event-title"
              value={form.title}
              onChange={(event) => setForm({ ...form, title: event.target.value })}
              required
            />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label>{t('events.date')}</Label>
              <Input
                type="date"
                value={form.date}
                onChange={(event) => setForm({ ...form, date: event.target.value })}
              />
            </div>
            <div className="space-y-2">
              <Label>{t('events.location')}</Label>
              <Input
                value={form.location}
                onChange={(event) => setForm({ ...form, location: event.target.value })}
              />
            </div>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label>{t('events.teamA')}</Label>
              <Select value={form.team_a_id} onChange={(event) => setForm({ ...form, team_a_id: event.target.value })}>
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
              <Select value={form.team_b_id} onChange={(event) => setForm({ ...form, team_b_id: event.target.value })}>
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
            <Button type="button" variant="ghost" onClick={close}>
              {t('common.cancel')}
            </Button>
            <Button type="submit" disabled={save.isPending}>
              {t('common.save')}
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  )
}
