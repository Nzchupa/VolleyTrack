import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Chips } from '@/components/ui/chips'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { teamsApi } from '@/lib/api'

import type { EventForm } from './eventForm'

// Same as the server's default; a colour input cannot show a CSS variable.
// DE: Wie der Standard des Servers; ein Farbfeld kann keine CSS-Variable zeigen.
const DEFAULT_TEAM_COLOR = '#22c55e'

interface FieldsProps {
  form: EventForm
  onChange: (form: EventForm) => void
}

interface DetailsProps extends FieldsProps {
  /** Title used when the field is left empty; without it the title is required. */
  suggestedTitle?: string
}

/** Kind, title, date and place of an event. */
export function EventDetails({ form, onChange, suggestedTitle }: DetailsProps) {
  const { t } = useTranslation()
  return (
    <>
      <div className="space-y-2">
        <p className="text-sm font-medium">{t('events.kind')}</p>
        <Chips
          label={t('events.kind')}
          items={[
            { value: 'match', label: t('events.kindMatch') },
            { value: 'training', label: t('events.kindTraining') },
          ]}
          value={form.kind}
          onChange={(kind) => onChange({ ...form, kind })}
        />
      </div>
      <div className="space-y-2">
        <Label htmlFor="event-title">{t('events.titleField')}</Label>
        <Input
          id="event-title"
          value={form.title}
          onChange={(change) => onChange({ ...form, title: change.target.value })}
          placeholder={suggestedTitle}
          required={!suggestedTitle}
        />
        {suggestedTitle && (
          <p className="text-xs text-muted-foreground">{t('events.titleHint')}</p>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="space-y-2">
          <Label htmlFor="event-date">{t('events.date')}</Label>
          <Input
            id="event-date"
            type="date"
            value={form.date}
            onChange={(change) => onChange({ ...form, date: change.target.value })}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor="event-location">{t('events.location')}</Label>
          <Input
            id="event-location"
            value={form.location}
            onChange={(change) => onChange({ ...form, location: change.target.value })}
          />
        </div>
      </div>
    </>
  )
}

/** Both teams of an event; a missing one can be added without leaving the dialog. */
export function EventTeams({ form, onChange }: FieldsProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const [name, setName] = useState('')
  const [color, setColor] = useState(DEFAULT_TEAM_COLOR)

  const create = useMutation({
    mutationFn: () =>
      teamsApi.create({ name: name.trim(), color_primary: color }),
    onSuccess: (team) => {
      queryClient.setQueryData<(typeof team)[]>(['teams'], (list) => [...(list ?? []), team])
      void queryClient.invalidateQueries({ queryKey: ['teams'] })
      if (!form.team_a_id) {
        onChange({ ...form, team_a_id: team.id })
      } else if (!form.team_b_id) {
        onChange({ ...form, team_b_id: team.id })
      }
      setName('')
      setColor(DEFAULT_TEAM_COLOR)
    },
    onError: (error) => toast.error(error.message),
  })

  const select = (key: 'team_a_id' | 'team_b_id', label: string, other: string) => (
    <div className="space-y-2">
      <Label htmlFor={`event-${key}`}>{label}</Label>
      <Select
        id={`event-${key}`}
        value={form[key]}
        onChange={(change) => onChange({ ...form, [key]: change.target.value })}
      >
        <option value="">{t('events.noTeam')}</option>
        {teams.data
          ?.filter((team) => team.id !== other)
          .map((team) => (
            <option key={team.id} value={team.id}>
              {team.name}
            </option>
          ))}
      </Select>
    </div>
  )

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        {select('team_a_id', t('events.teamA'), form.team_b_id)}
        {select('team_b_id', t('events.teamB'), form.team_a_id)}
      </div>
      <div className="space-y-2">
        <Label htmlFor="new-team">{t('events.newTeam')}</Label>
        <div className="flex gap-2">
          <Input
            id="new-team"
            className="min-w-0"
            value={name}
            onChange={(change) => setName(change.target.value)}
            onKeyDown={(event) => {
              // Enter adds the team instead of sending the form around it.
              // DE: Enter fügt das Team hinzu, statt das umgebende Formular zu senden.
              if (event.key === 'Enter') {
                event.preventDefault()
                if (name.trim() && !create.isPending) {
                  create.mutate()
                }
              }
            }}
          />
          <input
            type="color"
            aria-label={t('teams.colorPrimary')}
            title={t('teams.colorPrimary')}
            className="h-11 w-14 shrink-0 cursor-pointer rounded-md border border-input bg-secondary p-1 lg:h-10"
            value={color}
            onChange={(change) => setColor(change.target.value)}
          />
          <Button
            type="button"
            variant="outline"
            disabled={!name.trim() || create.isPending}
            onClick={() => create.mutate()}
          >
            <Plus size={16} aria-hidden />
            {t('events.addTeam')}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">{t('events.newTeamHint')}</p>
      </div>
    </>
  )
}
