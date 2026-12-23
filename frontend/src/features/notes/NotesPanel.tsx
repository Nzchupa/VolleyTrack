import { useEffect, useRef, useState, type RefObject } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, StickyNote, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { confirmAction } from '@/components/confirm'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { notForPlayer } from '@/features/player/keys'
import { frameAt } from '@/features/player/overlayFrames'
import type { PlayerControls } from '@/features/player/VideoPlayer'
import { notesApi, type Note } from '@/lib/api'
import { formatClock } from '@/lib/format'

const MAX_LENGTH = 500

interface NotesPanelProps {
  eventId: string
  videoId: string
  fps: number
  player: RefObject<PlayerControls>
  onSeek: (time: number) => void
}

/** Comments on moments of the open video. */
export function NotesPanel({ eventId, videoId, fps, player, onSeek }: NotesPanelProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  // `id` null = a new note (DE: `id` null = neue Notiz).
  const [draft, setDraft] = useState<{ id: string | null; frame: number; text: string } | null>(null)
  const resumeRef = useRef(false)
  const notes = useQuery({
    queryKey: ['notes', eventId],
    queryFn: () => notesApi.event(eventId),
  })
  const mine = (notes.data ?? []).filter((note) => note.video_id === videoId)

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['notes', eventId] })
  const onError = (error: Error) => toast.error(error.message)
  const save = useMutation({
    mutationFn: ({ id, frame, text }: { id: string | null; frame: number; text: string }) =>
      id ? notesApi.update(id, text) : notesApi.create(videoId, frame, text),
    // The text stays in the field when saving fails.
    // DE: Schlägt das Speichern fehl, bleibt der Text im Feld.
    onSuccess: () => {
      close()
      void refresh()
    },
    onError,
  })
  const remove = useMutation({ mutationFn: notesApi.remove, onSuccess: refresh, onError })

  function start() {
    if (draft) {
      return
    }
    resumeRef.current = player.current?.playing() ?? false
    player.current?.pause()
    setDraft({ id: null, frame: frameAt(player.current?.time() ?? 0, fps), text: '' })
  }
  function close() {
    setDraft(null)
    if (resumeRef.current) {
      player.current?.play()
    }
    resumeRef.current = false
  }
  function submit() {
    if (draft?.text.trim() && !save.isPending) {
      save.mutate({ ...draft, text: draft.text.trim() })
    }
  }

  // No dependencies: the handler must see the current draft.
  // DE: Ohne Abhängigkeiten: der Handler braucht den aktuellen Entwurf.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.code === 'KeyN' && !notForPlayer(event) && !event.shiftKey && !event.repeat) {
        event.preventDefault()
        start()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  })

  return (
    <section
      className="space-y-3 rounded-lg border border-border bg-card p-3"
      aria-label={t('notes.title')}
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="mr-1 text-sm font-semibold">{t('notes.title')}</h3>
        <Button size="sm" variant="outline" disabled={draft !== null} onClick={start}>
          <StickyNote size={14} aria-hidden />
          {t('notes.add')}
          <kbd className="font-sans text-xs opacity-70">N</kbd>
        </Button>
        {!draft && <span className="text-sm text-muted-foreground">{t('notes.hint')}</span>}
      </div>

      {draft && (
        <form
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault()
            submit()
          }}
        >
          <label className="block space-y-1 text-sm">
            <span>{t('notes.text', { time: formatClock(draft.frame / fps) })}</span>
            <textarea
              autoFocus
              rows={2}
              maxLength={MAX_LENGTH}
              value={draft.text}
              placeholder={t('notes.placeholder')}
              className="w-full rounded-md border border-input bg-secondary px-3 py-2 text-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              onChange={(event) => setDraft({ ...draft, text: event.target.value })}
              onKeyDown={(event) => {
                if (event.key === 'Escape') {
                  close()
                } else if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault()
                  submit()
                }
              }}
            />
          </label>
          <p className="text-xs text-muted-foreground">
            {t('notes.keys')} {t('notes.noNames')}
          </p>
          <div className="flex gap-2">
            <Button size="sm" type="submit" disabled={!draft.text.trim() || save.isPending}>
              {t('notes.save')}
            </Button>
            <Button size="sm" variant="outline" onClick={close}>
              {t('common.cancel')}
            </Button>
          </div>
        </form>
      )}

      {notes.isError && !notes.data && (
        <ErrorState error={notes.error} onRetry={() => void notes.refetch()} />
      )}
      {mine.length > 0 && (
        <ul className="max-h-64 divide-y divide-border overflow-y-auto">
          {mine.map((note) => (
            <NoteRow
              key={note.id}
              note={note}
              busy={remove.isPending || draft !== null}
              onSeek={onSeek}
              onEdit={() => setDraft({ id: note.id, frame: note.frame_idx, text: note.text })}
              onRemove={async () => {
                if (await confirmAction(t('confirm.deleteNote'), t('common.delete'))) {
                  remove.mutate(note.id)
                }
              }}
            />
          ))}
        </ul>
      )}
    </section>
  )
}

interface NoteRowProps {
  note: Note
  busy: boolean
  onSeek: (time: number) => void
  onEdit: () => void
  onRemove: () => void
}

function NoteRow({ note, busy, onSeek, onEdit, onRemove }: NoteRowProps) {
  const { t } = useTranslation()
  const time = formatClock(note.frame_idx / note.fps)
  return (
    <li className="flex items-start gap-2 py-1 text-sm">
      <button
        type="button"
        className="min-h-11 shrink-0 rounded px-1 text-left tabular-nums underline-offset-4 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-8"
        aria-label={t('notes.goTo', { time })}
        onClick={() => onSeek(note.frame_idx / note.fps)}
      >
        {time}
      </button>
      <p className="min-w-0 flex-1 self-center whitespace-pre-line break-words">
        {note.text}
        {note.rally_no != null && (
          <span className="text-muted-foreground"> · {t('notes.rally', { no: note.rally_no })}</span>
        )}
      </p>
      <Button
        size="sm"
        variant="ghost"
        disabled={busy}
        aria-label={t('notes.edit', { time })}
        onClick={onEdit}
      >
        <Pencil size={14} aria-hidden />
      </Button>
      <Button
        size="sm"
        variant="ghost"
        disabled={busy}
        aria-label={t('notes.remove', { time })}
        onClick={onRemove}
      >
        <Trash2 size={14} aria-hidden />
      </Button>
    </li>
  )
}
