import { useEffect, useState } from 'react'

import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { DERIVED_FROM_RALLIES } from '@/features/score/useRallyUpdate'
import { eventsApi, type Event } from '@/lib/api'

import { toForm, toPayload } from './eventForm'
import { EventDetails, EventTeams } from './EventFields'

interface EventDialogProps {
  open: boolean
  event: Event | null
  onClose: () => void
}

/** Edits an event; a new one is made in the EventWizard. */
export function EventDialog({ open, event, onClose }: EventDialogProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [form, setForm] = useState(() => toForm(event))

  // Fill in once per opening: a background refetch must not undo what is being typed.
  // DE: Einmal je Öffnen füllen; ein Nachladen darf Eingaben nicht verwerfen.
  useEffect(() => {
    if (open) {
      setForm(toForm(event))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, event?.id])

  const save = useMutation({
    mutationFn: () => eventsApi.update(event!.id, toPayload(form)),
    onSuccess: () => {
      // The teams decide the score and the names in the statistics.
      // DE: Die Teams bestimmen Spielstand und Namen in der Statistik.
      for (const key of ['events', 'event', ...DERIVED_FROM_RALLIES]) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      toast.success(t('common.saved'))
      onClose()
    },
    onError: (error) => toast.error(error.message),
  })

  return (
    <Dialog open={open && event !== null} onClose={onClose} title={t('events.edit')}>
      <form
        className="space-y-4"
        onSubmit={(submit) => {
          submit.preventDefault()
          save.mutate()
        }}
      >
        <EventDetails form={form} onChange={setForm} />
        <EventTeams form={form} onChange={setForm} />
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
