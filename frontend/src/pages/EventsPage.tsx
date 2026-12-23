import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { EventDialog } from '@/features/events/EventDialog'
import { eventsApi, teamsApi, type Event } from '@/lib/api'

export default function EventsPage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<Event | null>(null)
  const [kindFilter, setKindFilter] = useState('')
  const [search, setSearch] = useState('')

  const events = useQuery({
    queryKey: ['events', kindFilter, search],
    queryFn: () => eventsApi.list({ kind: kindFilter || undefined, q: search || undefined }),
  })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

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
  }

  function openCreate() {
    setEditing(null)
    setOpen(true)
  }

  function openEdit(event: Event) {
    setEditing(event)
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
      ) : kindFilter || search ? (
        <EmptyState text={t('pages.events.nothingFound')}>
          <Button
            variant="outline"
            onClick={() => {
              setKindFilter('')
              setSearch('')
            }}
          >
            {t('common.showAll')}
          </Button>
        </EmptyState>
      ) : (
        <EmptyState text={t('pages.events.empty')}>
          <Button onClick={openCreate}>
            <Plus size={16} />
            {t('pages.events.action')}
          </Button>
        </EmptyState>
      )}

      <EventDialog open={open} event={editing} onClose={close} />
    </div>
  )
}
