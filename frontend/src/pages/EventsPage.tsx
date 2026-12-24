import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChartColumn, Pencil, Plus, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { confirmAction } from '@/components/confirm'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { EventDialog } from '@/features/events/EventDialog'
import { EventWizard } from '@/features/events/EventWizard'
import { FirstSteps } from '@/features/events/FirstSteps'
import { eventsApi, teamsApi, type Event } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { cn } from '@/lib/utils'

export default function EventsPage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [creating, setCreating] = useState(false)
  const [editing, setEditing] = useState<Event | null>(null)
  const [kindFilter, setKindFilter] = useState('')
  const [search, setSearch] = useState('')

  const events = useQuery({
    queryKey: ['events', kindFilter, search],
    queryFn: () => eventsApi.list({ kind: kindFilter || undefined, q: search || undefined }),
  })
  // Nothing to search or filter yet.  DE: Noch nichts zu suchen oder zu filtern.
  const firstVisit = events.data?.length === 0 && !kindFilter && !search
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

  const openCreate = () => setCreating(true)

  /** "3 відео · оброблено 1", so the list says where work is left. */
  function videosText(event: Event) {
    const counts = event.video_counts ?? {}
    const total = Object.values(counts).reduce((sum, count) => sum + count, 0)
    if (total === 0) return t('events.noVideos')
    return [
      t('events.videos', { count: total }),
      total === counts.processed
        ? t('events.allProcessed')
        : counts.processed && t('events.processed', { count: counts.processed }),
      counts.processing && t('events.processing', { count: counts.processing }),
      counts.failed && t('events.failed', { count: counts.failed }),
    ]
      .filter(Boolean)
      .join(' · ')
  }

  const teamName = (id: string | null) =>
    id ? (teams.data?.find((team) => team.id === id)?.name ?? '—') : ''

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-bold md:text-3xl">{t('pages.events.title')}</h1>
        {!firstVisit && (
          <Button onClick={openCreate}>
            <Plus size={16} />
            {t('pages.events.action')}
          </Button>
        )}
      </div>

      {!firstVisit && <div className="mt-4 flex flex-wrap gap-2">
        <Select
          className="w-40"
          aria-label={t('events.kind')}
          value={kindFilter}
          onChange={(event) => setKindFilter(event.target.value)}
        >
          <option value="">{t('events.allKinds')}</option>
          <option value="match">{t('events.kindMatch')}</option>
          <option value="training">{t('events.kindTraining')}</option>
        </Select>
        <Input
          className="w-56"
          type="search"
          aria-label={t('events.search')}
          placeholder={t('events.search')}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>}

      {events.isPending ? (
        <p className="mt-6 text-muted-foreground">{t('common.loading')}</p>
      ) : events.data && events.data.length > 0 ? (
        <div className="mt-4 space-y-2">
          {events.data.map((event) => (
            <Card key={event.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 sm:flex-nowrap">
              <div className="order-1 mr-auto shrink-0 text-sm text-muted-foreground sm:order-none sm:mr-0 sm:w-24">{event.date ? formatDate(event.date) : '—'}</div>
              <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
                <Link to={`/events/${event.id}`} className="block break-words font-semibold hover:underline sm:truncate">
                  {event.title}
                </Link>
                <div className="break-words text-sm text-muted-foreground sm:truncate">
                  {event.location ?? ''}
                  {event.location && (event.team_a_id || event.team_b_id) ? ' · ' : ''}
                  {[teamName(event.team_a_id), teamName(event.team_b_id)].filter(Boolean).join(' — ')}
                </div>
                <div className="text-sm text-muted-foreground">{videosText(event)}</div>
              </div>
              <Badge className="order-1 sm:order-none" variant={event.kind === 'match' ? 'default' : 'secondary'}>
                {event.kind === 'match' ? t('events.kindMatch') : t('events.kindTraining')}
              </Badge>
              {(event.video_counts?.processed ?? 0) > 0 && (
                <Link
                  to={`/events/${event.id}?tab=overview`}
                  aria-label={t('events.statsNamed', { name: event.title })}
                  className={cn(
                    buttonVariants({ variant: 'outline', size: 'sm' }),
                    'order-2 basis-full sm:order-none sm:basis-auto',
                  )}
                >
                  <ChartColumn size={16} />
                  {t('event.openStats')}
                </Link>
              )}
              <Button
                variant="ghost"
                size="icon"
                className="order-1 sm:order-none"
                onClick={() => setEditing(event)}
                aria-label={t('events.editNamed', { name: event.title })}
              >
                <Pencil size={16} />
              </Button>
              <Button
                variant="ghost"
                size="icon"
                className="order-1 sm:order-none"
                onClick={async () => {
                  if (await confirmAction(t('confirm.deleteEvent'), t('common.delete'))) {
                    remove.mutate(event.id)
                  }
                }}
                aria-label={t('events.deleteNamed', { name: event.title })}
              >
                <Trash2 size={16} />
              </Button>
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
        <FirstSteps>
          <Button onClick={openCreate}>
            <Plus size={16} />
            {t('pages.events.action')}
          </Button>
        </FirstSteps>
      )}

      <EventWizard open={creating} onClose={() => setCreating(false)} />
      <EventDialog open={editing !== null} event={editing} onClose={() => setEditing(null)} />
    </div>
  )
}
