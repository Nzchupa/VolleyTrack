import { useRef, useState } from 'react'

import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Upload, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { useUploadVideos } from '@/features/upload/useUploadVideos'
import { eventsApi } from '@/lib/api'
import { formatBytes } from '@/lib/format'
import { cn } from '@/lib/utils'

import { toForm, toPayload } from './eventForm'
import { EventDetails, EventTeams } from './EventFields'

const STEPS = ['details', 'teams', 'videos'] as const

/** New event in three steps; only the title is required, the rest can be added later. */
export function EventWizard({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  return (
    <Dialog open={open} onClose={onClose} title={t('events.create')} className="max-w-lg">
      <Steps onClose={onClose} />
    </Dialog>
  )
}

function Steps({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const uploadVideos = useUploadVideos()
  const fileRef = useRef<HTMLInputElement>(null)
  const [step, setStep] = useState(0)
  const [form, setForm] = useState(() => toForm(null))
  const [files, setFiles] = useState<File[]>([])
  const last = step === STEPS.length - 1

  const create = useMutation({
    mutationFn: () => eventsApi.create(toPayload(form)),
    onSuccess: (event) => {
      void queryClient.invalidateQueries({ queryKey: ['events'] })
      uploadVideos(event.id, files)
      onClose()
      navigate(`/events/${event.id}`)
    },
    onError: (error) => toast.error(error.message),
  })

  return (
    <form
      className="space-y-4"
      onSubmit={(submit) => {
        submit.preventDefault()
        if (!last) {
          setStep(step + 1)
        } else if (!create.isPending) {
          create.mutate()
        }
      }}
    >
      <ol className="flex gap-2 text-sm">
        {STEPS.map((key, index) => (
          <li
            key={key}
            aria-current={index === step ? 'step' : undefined}
            className={cn(
              'flex-1 border-b-2 pb-1',
              index <= step ? 'border-primary' : 'border-border',
              index === step ? 'font-medium' : 'text-muted-foreground',
            )}
          >
            {index + 1}. {t(`events.step.${key}`)}
          </li>
        ))}
      </ol>

      {step === 0 && <EventDetails form={form} onChange={setForm} />}
      {step === 1 && (
        <>
          <p className="text-sm text-muted-foreground">{t('events.teamsHint')}</p>
          <EventTeams form={form} onChange={setForm} />
        </>
      )}
      {step === 2 && (
        <div
          className="space-y-3"
          onDragOver={(drag) => drag.preventDefault()}
          onDrop={(drag) => {
            drag.preventDefault()
            setFiles([...files, ...drag.dataTransfer.files])
          }}
        >
          <p className="text-sm text-muted-foreground">{t('events.videosHint')}</p>
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            className="flex w-full flex-col items-center gap-2 rounded-lg border-2 border-dashed border-input p-6 text-sm hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <Upload size={20} aria-hidden />
            {t('events.chooseVideos')}
          </button>
          <input
            ref={fileRef}
            type="file"
            accept="video/*"
            multiple
            className="hidden"
            aria-label={t('events.chooseVideos')}
            onChange={(change) => {
              setFiles([...files, ...(change.target.files ?? [])])
              change.target.value = ''
            }}
          />
          {files.map((file, index) => (
            <div key={`${file.name}-${index}`} className="flex items-center gap-2 text-sm">
              <span className="min-w-0 flex-1 truncate">{file.name}</span>
              <span className="text-muted-foreground tabular-nums">{formatBytes(file.size)}</span>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label={t('events.removeFile', { name: file.name })}
                onClick={() => setFiles(files.filter((_, at) => at !== index))}
              >
                <X size={16} />
              </Button>
            </div>
          ))}
        </div>
      )}

      <div className="flex justify-between gap-2">
        <Button
          type="button"
          variant="ghost"
          onClick={() => (step === 0 ? onClose() : setStep(step - 1))}
        >
          {step === 0 ? t('common.cancel') : t('common.back')}
        </Button>
        {/* Separate keys: a double click on "Далі" must not press the button that replaces it.
            DE: Eigene Keys: Ein Doppelklick auf „Далі“ darf den nachfolgenden Knopf nicht treffen. */}
        <Button key={step} type="submit" disabled={create.isPending}>
          {last ? t('events.finish') : t('common.next')}
        </Button>
      </div>
    </form>
  )
}
