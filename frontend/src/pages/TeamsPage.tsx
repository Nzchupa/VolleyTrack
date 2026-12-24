import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Binoculars, Pencil, Plus, Trash2, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { confirmAction } from '@/components/confirm'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Dialog } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Eyedropper } from '@/features/teams/Eyedropper'
import { playersApi, teamsApi, type Team } from '@/lib/api'
import { cn } from '@/lib/utils'

interface TeamForm {
  name: string
  color_primary: string
  color_libero: string
  is_mine: boolean
}

const EMPTY: TeamForm = { name: '', color_primary: '#22C55E', color_libero: '', is_mine: false }

export default function TeamsPage() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [open, setOpen] = useState(false)
  const [editing, setEditing] = useState<Team | null>(null)
  const [form, setForm] = useState<TeamForm>(EMPTY)
  const [eyedropperOpen, setEyedropperOpen] = useState(false)

  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })

  const save = useMutation({
    mutationFn: (data: TeamForm) => {
      const payload = { ...data, color_libero: data.color_libero || null }
      return editing ? teamsApi.update(editing.id, payload) : teamsApi.create(payload)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['teams'] })
      toast.success(t('common.saved'))
      close()
    },
    onError: (error) => toast.error(error.message),
  })

  const remove = useMutation({
    mutationFn: (id: string) => teamsApi.remove(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['teams'] })
      // Events and tracks lose their link to the team.
      queryClient.invalidateQueries({ queryKey: ['events'] })
      queryClient.invalidateQueries({ queryKey: ['tracks'] })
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

  function openEdit(team: Team) {
    setEditing(team)
    setForm({
      name: team.name,
      color_primary: team.color_primary,
      color_libero: team.color_libero ?? '',
      is_mine: team.is_mine,
    })
    setOpen(true)
  }

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-bold md:text-3xl">{t('pages.teams.title')}</h1>
        <Button onClick={openCreate}>
          <Plus size={16} />
          {t('pages.teams.action')}
        </Button>
      </div>

      {teams.isPending ? (
        <p className="mt-6 text-muted-foreground">{t('common.loading')}</p>
      ) : teams.data && teams.data.length > 0 ? (
        <div className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {teams.data.map((team) => (
            <TeamCard
              key={team.id}
              team={team}
              onEdit={() => openEdit(team)}
              onDelete={async () => {
                if (await confirmAction(t('confirm.deleteTeam'), t('common.delete'))) {
                  remove.mutate(team.id)
                }
              }}
            />
          ))}
        </div>
      ) : teams.isError ? (
        <ErrorState error={teams.error} onRetry={() => void teams.refetch()} />
      ) : (
        <EmptyState text={t('pages.teams.empty')}>
          <Button onClick={openCreate}>
            <Plus size={16} />
            {t('pages.teams.action')}
          </Button>
        </EmptyState>
      )}

      <Dialog open={open} onClose={close} title={editing ? t('teams.edit') : t('teams.create')}>
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault()
            save.mutate(form)
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="team-name">{t('teams.name')}</Label>
            <Input
              id="team-name"
              value={form.name}
              onChange={(event) => setForm({ ...form, name: event.target.value })}
              required
            />
          </div>
          <div className="flex gap-4">
            <div className="space-y-2">
              <Label htmlFor="team-color">{t('teams.colorPrimary')}</Label>
              <input
                id="team-color"
                type="color"
                className="h-11 w-16 lg:h-10 cursor-pointer rounded-md border border-input bg-secondary"
                value={form.color_primary}
                onChange={(event) => setForm({ ...form, color_primary: event.target.value })}
              />
              <Button type="button" variant="outline" size="sm" onClick={() => setEyedropperOpen(true)}>
                {t('teams.eyedropper')}
              </Button>
            </div>
            <div className="space-y-2">
              <Label htmlFor="team-libero">{t('teams.colorLibero')}</Label>
              <input
                id="team-libero"
                type="color"
                className="h-11 w-16 lg:h-10 cursor-pointer rounded-md border border-input bg-secondary"
                value={form.color_libero || '#000000'}
                onChange={(event) => setForm({ ...form, color_libero: event.target.value })}
              />
            </div>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={form.is_mine}
              onChange={(event) => setForm({ ...form, is_mine: event.target.checked })}
            />
            {t('teams.isMine')}
          </label>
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

      <Eyedropper
        open={eyedropperOpen}
        onClose={() => setEyedropperOpen(false)}
        onPick={(color) => setForm({ ...form, color_primary: color })}
      />
    </div>
  )
}

function TeamCard({ team, onEdit, onDelete }: { team: Team; onEdit: () => void; onDelete: () => void }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [number, setNumber] = useState('')

  const players = useQuery({ queryKey: ['players', team.id], queryFn: () => playersApi.list(team.id) })

  const addPlayer = useMutation({
    mutationFn: (value: number) => playersApi.create(team.id, value),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['players', team.id] })
      setNumber('')
    },
    onError: (error) => toast.error(error.message),
  })

  const removePlayer = useMutation({
    mutationFn: (id: string) => playersApi.remove(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['players', team.id] })
      queryClient.invalidateQueries({ queryKey: ['tracks'] })
    },
    onError: (error) => toast.error(error.message),
  })

  return (
    <Card>
      <div className="flex items-center gap-2">
        <span
          className="h-3 w-3 shrink-0 rounded-full border border-border"
          style={{ backgroundColor: team.color_primary }}
        />
        <span className="min-w-0 flex-1 truncate font-semibold">{team.name}</span>
        {team.is_mine && <Badge>{t('teams.isMine')}</Badge>}
        <Button
          variant="ghost"
          size="icon"
          onClick={onEdit}
          aria-label={t('events.editNamed', { name: team.name })}
        >
          <Pencil size={16} />
        </Button>
        <Button
          variant="ghost"
          size="icon"
          onClick={onDelete}
          aria-label={t('events.deleteNamed', { name: team.name })}
        >
          <Trash2 size={16} />
        </Button>
      </div>

      {players.isError && (
        <ErrorState error={players.error} onRetry={() => void players.refetch()} />
      )}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {players.data?.map((player) => (
          <span
            key={player.id}
            className="inline-flex items-center gap-1 rounded-full bg-muted pl-3 text-sm tabular-nums"
          >
            <Link
              to={`/teams/${team.id}/players/${player.number}`}
              aria-label={t('profile.open', { number: player.number })}
              className="inline-flex min-h-11 min-w-6 items-center justify-center rounded underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-8"
            >
              {player.number}
            </Link>
            <button
              type="button"
              className="inline-flex h-11 w-11 items-center justify-center rounded-full hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:h-8 lg:w-8"
              onClick={async () => {
                if (await confirmAction(t('confirm.deletePlayer'), t('common.delete'))) {
                  removePlayer.mutate(player.id)
                }
              }}
              aria-label={t('teams.deleteNumber', { number: player.number })}
            >
              <X size={14} />
            </button>
          </span>
        ))}
        <form
          onSubmit={(event) => {
            event.preventDefault()
            const value = Number(number)
            if (Number.isInteger(value) && value > 0) {
              addPlayer.mutate(value)
            }
          }}
        >
          <input
            type="number"
            min={1}
            max={99}
            value={number}
            onChange={(event) => setNumber(event.target.value)}
            placeholder={t('teams.number')}
            aria-label={t('teams.addNumber')}
            className="h-11 w-20 rounded-full border border-input bg-transparent px-3 text-sm lg:h-8"
          />
        </form>
      </div>
      <Link
        to={`/teams/${team.id}/scout`}
        className={cn(buttonVariants({ variant: 'outline', size: 'sm' }), 'mt-3')}
      >
        <Binoculars size={16} />
        {t('scout.open')}
      </Link>
    </Card>
  )
}
