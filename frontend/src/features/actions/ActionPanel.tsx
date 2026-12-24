import { useEffect, useState } from 'react'

import { useQueries, useQuery } from '@tanstack/react-query'
import { Check, ChevronDown, ChevronUp, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { notForPlayer } from '@/features/player/keys'
import {
  ACTION_KINDS,
  actionsApi,
  eventsApi,
  playersApi,
  teamsApi,
  UNSURE,
  type ActionTag,
  type Rally,
  type Team,
} from '@/lib/api'
import { formatClock } from '@/lib/format'
import { useStoredFlag } from '@/lib/useStored'
import { cn } from '@/lib/utils'

import { rallyAt } from './rallyAt'
import type { ActionTagging } from './useActionTagging'

interface ActionPanelProps {
  eventId: string
  videoId: string
  fps: number
  currentTime: number
  rallies: Rally[]
  tagging: ActionTagging
  onSeek: (time: number) => void
  /** Show the list in full: where it is confirmed as a whole, nothing may hide below its edge. */
  fullList?: boolean
}

/** Tag what players do: a key or button for the action, a click for the player. */
export function ActionPanel({
  eventId,
  videoId,
  fps,
  currentTime,
  rallies,
  tagging,
  onSeek,
  fullList = false,
}: ActionPanelProps) {
  const { t } = useTranslation()
  const { pending, picked, saved } = tagging
  const [showAll, setShowAll] = useState(false)
  // Folded away until asked for: most people only watch. A key 1–9 opens it too.
  // DE: Eingeklappt, bis es gebraucht wird; die Tasten 1–9 öffnen es ebenfalls.
  const [wanted, setWanted] = useStoredFlag('volleytrack.actionPanel', false)
  const open = wanted || fullList
  const started = pending !== null
  useEffect(() => {
    if (started && !wanted) {
      setWanted(true)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [started])
  const tags = useQuery({
    queryKey: ['actions', videoId],
    queryFn: () => actionsApi.list(videoId),
  })
  const event = useQuery({ queryKey: ['event', eventId], queryFn: () => eventsApi.get(eventId) })
  const allTeams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const teamOf = (id: string) => allTeams.data?.find((team) => team.id === id)
  // A training may have no teams: offer all of them then.
  // DE: Ein Training hat evtl. keine Teams: dann alle anbieten.
  const own = [event.data?.team_a_id, event.data?.team_b_id]
    .map((id) => id && teamOf(id))
    .filter((team): team is Team => !!team)
  const teams = own.length > 0 ? own : (allTeams.data ?? [])

  // No dependencies: the handler must see the current selection.
  // DE: Ohne Abhängigkeiten: der Handler braucht die aktuelle Auswahl.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === 'Escape' && pending && !document.querySelector('[role=dialog]')) {
        tagging.cancel()
        return
      }
      if (notForPlayer(event) || event.shiftKey || event.repeat) {
        return
      }
      // The key itself, not its letter: works with every keyboard layout.
      // DE: Die Taste selbst, nicht ihr Zeichen: geht mit jedem Tastaturlayout.
      const kind = ACTION_KINDS[Number(/^(?:Digit|Numpad)([1-9])$/.exec(event.code)?.[1]) - 1]
      if (kind) {
        event.preventDefault()
        tagging.start(kind)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  })

  const who = (tag: Pick<ActionTag, 'team_id' | 'number'>) =>
    [teamOf(tag.team_id)?.name, tag.number != null ? `№${tag.number}` : null]
      .filter(Boolean)
      .join(' ')

  const all = tags.data ?? []
  const rally = rallyAt(rallies, Math.round(currentTime * fps), fps)
  const inRally = rally ? all.filter((tag) => rallyAt(rallies, tag.frame_idx, fps) === rally) : []
  const shown = showAll ? all : inRally

  if (!open) {
    return (
      <section
        className="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-border bg-card p-3"
        aria-label={t('actions.title')}
      >
        <h3 className="text-sm font-semibold">{t('actions.title')}</h3>
        <p className="min-w-0 flex-1 basis-56 text-sm text-muted-foreground">
          {t('actions.closedHint')}
        </p>
        <Button size="sm" variant="outline" aria-expanded={false} onClick={() => setWanted(true)}>
          {t('common.show')}
          <ChevronDown size={16} aria-hidden />
        </Button>
      </section>
    )
  }

  return (
    <section
      className="space-y-3 rounded-lg border border-border bg-card p-3"
      aria-label={t('actions.title')}
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="mr-1 text-sm font-semibold">{t('actions.title')}</h3>
        {ACTION_KINDS.map((kind, index) => (
          <Button
            key={kind}
            size="sm"
            variant={pending?.kind === kind ? 'default' : 'outline'}
            aria-pressed={pending?.kind === kind}
            onClick={() => tagging.start(kind)}
          >
            {t(`actions.kind.${kind}`)}
            <kbd className="font-sans text-xs opacity-70">{index + 1}</kbd>
          </Button>
        ))}
        {!fullList && (
          <Button
            size="sm"
            variant="ghost"
            className="ml-auto"
            aria-expanded
            onClick={() => {
              // An action waiting for its player would wait on unseen.
              // DE: Eine Aktion, die auf ihren Spieler wartet, bliebe sonst unsichtbar offen.
              tagging.cancel()
              setWanted(false)
            }}
          >
            {t('common.hide')}
            <ChevronUp size={16} aria-hidden />
          </Button>
        )}
      </div>

      <div className="text-sm" aria-live="polite">
        {pending ? (
          <p className="font-medium">
            {t(picked ? 'actions.needNumber' : 'actions.who', {
              action: t(`actions.kind.${pending.kind}`),
              time: formatClock(pending.frame / fps),
            })}
          </p>
        ) : picked && picked.info.number != null ? (
          <p>{t('actions.pickKey', { label: picked.info.label })}</p>
        ) : saved ? (
          <p className="flex flex-wrap items-center gap-2">
            {t('actions.saved', {
              action: t(`actions.kind.${saved.kind}`),
              who: who(saved),
              time: formatClock(saved.frame_idx / fps),
            })}
            <Button
              size="sm"
              variant="outline"
              disabled={tagging.removing}
              onClick={() => tagging.remove(saved)}
            >
              {t('actions.undo')}
            </Button>
          </p>
        ) : (
          <p className="text-muted-foreground">{t('actions.hint')}</p>
        )}
      </div>

      {pending && (
        <PlayerChoice teams={teams} onChoose={tagging.choose} onCancel={tagging.cancel} />
      )}

      {tags.isError && !tags.data && (
        <ErrorState error={tags.error} onRetry={() => void tags.refetch()} />
      )}
      {all.length > 0 && (
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className="text-muted-foreground">
              {showAll
                ? t('actions.inVideo', { count: all.length })
                : rally
                  ? t('actions.inRally', {
                      no: rallies.indexOf(rally) + 1,
                      count: inRally.length,
                    })
                  : t('actions.noRally')}
            </span>
            <Button size="sm" variant="ghost" onClick={() => setShowAll((value) => !value)}>
              {showAll ? t('actions.showRally') : t('actions.showAll', { count: all.length })}
            </Button>
          </div>
          <ul className={cn('flex flex-wrap gap-2', !fullList && 'max-h-48 overflow-y-auto')}>
            {shown.map((tag) => {
              const text = [formatClock(tag.frame_idx / fps), t(`actions.kind.${tag.kind}`), who(tag)]
                .filter(Boolean)
                .join(' · ')
              return (
                <li
                  key={tag.id}
                  className={cn(
                    'flex items-center rounded-md border border-border text-sm',
                    tag.source === 'auto' && 'border-dashed',
                    tag.kind === 'none' && 'text-muted-foreground',
                  )}
                >
                  <button
                    type="button"
                    className="flex min-h-11 items-center gap-2 rounded px-2 text-left tabular-nums hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-8"
                    onClick={() => onSeek(tag.frame_idx / fps)}
                  >
                    <TeamDot team={teamOf(tag.team_id)} />
                    {text}
                    {tag.source === 'auto' && (
                      <span className="text-xs text-muted-foreground">
                        {t((tag.confidence ?? 1) < UNSURE ? 'actions.autoUnsure' : 'actions.auto')}
                      </span>
                    )}
                  </button>
                  {tag.source === 'auto' && (
                    <button
                      type="button"
                      className="flex min-h-11 min-w-11 items-center justify-center rounded text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-8 lg:min-w-8"
                      aria-label={t('actions.confirm', { tag: text })}
                      disabled={tagging.removing}
                      onClick={() => tagging.confirm(tag)}
                    >
                      <Check size={14} aria-hidden />
                    </button>
                  )}
                  <button
                    type="button"
                    className="flex min-h-11 min-w-11 items-center justify-center rounded text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-8 lg:min-w-8"
                    aria-label={t('actions.remove', { tag: text })}
                    disabled={tagging.removing}
                    onClick={() => tagging.remove(tag)}
                  >
                    <X size={14} aria-hidden />
                  </button>
                </li>
              )
            })}
          </ul>
          {shown.some((tag) => tag.source === 'auto') && (
            <p className="text-xs text-muted-foreground">{t('actions.autoHint')}</p>
          )}
        </div>
      )}
    </section>
  )
}

function TeamDot({ team }: { team: Team | undefined }) {
  return (
    // Team colours are the owner's data (team library), not UI styling.
    // DE: Teamfarben sind Nutzerdaten (Teambibliothek), kein UI-Styling.
    <span
      className="h-2.5 w-2.5 shrink-0 rounded-full border border-border"
      style={{ backgroundColor: team?.color_primary }}
      aria-hidden
    />
  )
}

interface PlayerChoiceProps {
  teams: Team[]
  onChoose: (teamId: string, number: number | null) => void
  onCancel: () => void
}

/** The known numbers of the teams, for players who cannot be clicked in the picture. */
function PlayerChoice({ teams, onChoose, onCancel }: PlayerChoiceProps) {
  const { t } = useTranslation()
  const players = useQueries({
    queries: teams.map((team) => ({
      queryKey: ['players', team.id],
      queryFn: () => playersApi.list(team.id),
    })),
  })
  return (
    <div className="space-y-2">
      {teams.length === 0 && <p className="text-sm">{t('player.noTeams')}</p>}
      {teams.map((team, index) => (
        <div
          key={team.id}
          role="group"
          aria-label={team.name}
          className="flex flex-wrap items-center gap-1"
        >
          <span className="mr-1 flex items-center gap-2 text-sm">
            <TeamDot team={team} />
            {team.name}
          </span>
          {[...(players[index].data ?? [])]
            .sort((a, b) => a.number - b.number)
            .map((player) => (
              <Button
                key={player.id}
                size="sm"
                variant="outline"
                className="min-w-11 px-2 tabular-nums lg:min-w-9"
                aria-label={`${team.name} №${player.number}`}
                onClick={() => onChoose(team.id, player.number)}
              >
                {player.number}
              </Button>
            ))}
          <Button size="sm" variant="ghost" onClick={() => onChoose(team.id, null)}>
            {t('actions.unknownPlayer')}
          </Button>
        </div>
      ))}
      <Button size="sm" variant="outline" onClick={onCancel}>
        {t('common.cancel')} <kbd className="font-sans text-xs opacity-70">Esc</kbd>
      </Button>
    </div>
  )
}
