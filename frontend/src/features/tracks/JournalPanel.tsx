import { Undo2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { formatClock } from '@/features/player/exportRequest'
import type { Team, TrackEdit } from '@/lib/api'

import { journal, type JournalEntry } from './journal'

interface JournalPanelProps {
  edits: TrackEdit[]
  teams: Team[]
  fps: number
  disabled: boolean
  onUndo: (editId: string) => void
}

/** Everything changed by hand in this video; each change can be taken back on its own. */
export function JournalPanel({ edits, teams, fps, disabled, onUndo }: JournalPanelProps) {
  const { t } = useTranslation()
  const entries = journal(edits)

  function describe(entry: JournalEntry): string {
    const tracks = entry.trackNos.map((no) => `#${no}`).join(', ')
    const team = teams.find((item) => item.id === entry.teamId)?.name ?? ''
    return t(`editor.journalOp.${entry.op}`, {
      tracks,
      number: entry.number,
      team,
      identity: entry.identity || '—',
      time: entry.frame != null ? formatClock(entry.frame / fps) : '',
    })
  }

  return (
    <details className="rounded-md border border-border bg-card p-3 text-sm">
      <summary className="cursor-pointer font-medium">
        {t('editor.journal', { count: entries.length })}
      </summary>
      {entries.length === 0 ? (
        <p className="mt-2 text-muted-foreground">{t('editor.journalEmpty')}</p>
      ) : (
        <ul className="mt-2 max-h-64 space-y-1 overflow-y-auto">
          {entries.map((entry) => (
            <li key={entry.id} className="flex items-center gap-2">
              <span className="min-w-0 flex-1 break-words">{describe(entry)}</span>
              <Button
                size="sm"
                variant="ghost"
                disabled={disabled}
                aria-label={t('editor.undoThis', { action: describe(entry) })}
                title={t('editor.undo')}
                onClick={() => onUndo(entry.id)}
              >
                <Undo2 size={16} />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </details>
  )
}
