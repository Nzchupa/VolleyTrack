import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { jobErrorText } from '@/features/jobs/jobError'
import { stageText } from '@/features/jobs/stageText'
import type { Starters, Team } from '@/lib/api'

import { NumberChoices } from './NumberChoices'
import type { OpenSuggestion } from './suggestions'

interface SuggestionsPanelProps {
  starters: Starters | undefined
  open: OpenSuggestion[]
  // Marked players without a number for whom one was read.
  hints: number
  teams: Team[]
  requesting: boolean
  choices: (teamId: string | null) => number[]
  onSearch: () => void
  onAccept: (player: OpenSuggestion, number: number | null) => void
  onAcceptAll: () => void
  onDismiss: (player: OpenSuggestion) => void
}

/** Players and numbers the program found on this frame, to be confirmed by the owner. */
export function SuggestionsPanel({
  starters,
  open,
  hints,
  teams,
  requesting,
  choices,
  onSearch,
  onAccept,
  onAcceptAll,
  onDismiss,
}: SuggestionsPanelProps) {
  const { t } = useTranslation()
  const status = starters?.status ?? 'none'
  const searching = status === 'queued' || status === 'running'
  const sure = open.filter((player) => player.sure).length + hints

  return (
    <section
      aria-label={t('calibration.suggest.title')}
      className="space-y-3 rounded-lg border border-border bg-card p-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant={status === 'ready' ? 'outline' : 'default'}
          onClick={onSearch}
          disabled={searching || requesting}
        >
          {t(status === 'ready' ? 'calibration.suggest.again' : 'calibration.suggest.find')}
        </Button>
        {status === 'ready' && sure > 0 && (
          <Button onClick={onAcceptAll}>{t('calibration.suggest.acceptAll', { count: sure })}</Button>
        )}
      </div>

      {searching && (
        <div role="status" className="space-y-1 text-sm">
          <p>
            {status === 'queued'
              ? t('calibration.suggest.queued')
              : stageText(t, starters?.stage ?? null) || t('calibration.suggest.running')}
          </p>
          {status === 'running' && <Progress value={(starters?.progress ?? 0) * 100} />}
        </div>
      )}
      {status === 'failed' && (
        <p role="alert" className="text-sm text-destructive">
          {jobErrorText(t, starters?.error ?? 'unknown', 'starters')}
        </p>
      )}
      {(status === 'none' || status === 'failed') && (
        <p className="text-sm text-muted-foreground">{t('calibration.suggest.hint')}</p>
      )}
      {status === 'ready' && starters?.players.length === 0 && (
        <p className="text-sm">{t('calibration.suggest.nobody')}</p>
      )}
      {status === 'ready' && (starters?.players.length ?? 0) > 0 && open.length === 0 && (
        <p className="text-sm text-muted-foreground">{t('calibration.suggest.allDone')}</p>
      )}

      {open.length > 0 && (
        <>
          <p className="text-sm text-muted-foreground">{t('calibration.suggest.confirmHint')}</p>
          <ul className="space-y-2">
            {open.map((player) => {
              const team =
                teams.find((item) => item.id === player.teamId)?.name ??
                t(`calibration.players.${player.side}`)
              return (
                <li
                  key={player.key}
                  className="flex flex-wrap items-center gap-2 rounded-md border border-dashed border-border p-2 text-sm"
                >
                  {/* Narrow: who and ✕ in one line, the buttons below. */}
                  <span
                    className={
                      player.side === 'far' ? 'font-bold text-warning' : 'font-bold text-primary'
                    }
                  >
                    {player.number === null
                      ? t('calibration.suggest.unread')
                      : t('calibration.suggest.isIt', { number: player.number })}
                  </span>
                  <span className="text-muted-foreground">{team}</span>
                  {player.number !== null && !player.sure && (
                    <span className="text-muted-foreground">{t('calibration.suggest.unsure')}</span>
                  )}
                  <div className="order-last flex w-full flex-wrap items-center gap-2 sm:order-none sm:w-auto">
                    {player.number !== null ? (
                      <>
                        <Button size="sm" onClick={() => onAccept(player, player.number)}>
                          {t('calibration.suggest.yes')}
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => onAccept(player, null)}>
                          {t('calibration.suggest.other')}
                        </Button>
                      </>
                    ) : (
                      <>
                        <NumberChoices
                          numbers={choices(player.teamId)}
                          onPick={(number) => onAccept(player, number)}
                        />
                        <Button size="sm" variant="outline" onClick={() => onAccept(player, null)}>
                          {t('calibration.suggest.type')}
                        </Button>
                      </>
                    )}
                  </div>
                  <Button
                    size="icon"
                    variant="ghost"
                    className="ml-auto"
                    aria-label={t('calibration.suggest.dismiss')}
                    title={t('calibration.suggest.dismiss')}
                    onClick={() => onDismiss(player)}
                  >
                    <X size={16} aria-hidden />
                  </Button>
                </li>
              )
            })}
          </ul>
        </>
      )}
    </section>
  )
}
