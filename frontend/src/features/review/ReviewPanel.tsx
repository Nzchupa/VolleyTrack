import { useEffect, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Check, RotateCcw } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { ActionPanel } from '@/features/actions/ActionPanel'
import { useActionTagging } from '@/features/actions/useActionTagging'
import { AssignForm } from '@/features/player/AssignForm'
import { notForPlayer } from '@/features/player/keys'
import { playSpans } from '@/features/player/rallySpans'
import { VideoPlayer, type PlayerControls } from '@/features/player/VideoPlayer'
import { DERIVED_FROM_RALLIES } from '@/features/score/useRallyUpdate'
import { ralliesApi, reviewApi, teamsApi, type DoubtfulRally, type RallyAnswer, type Team } from '@/lib/api'
import { cn } from '@/lib/utils'

interface ReviewPanelProps {
  eventId: string
  onClose: () => void
}

const TEAM_KEYS = ['Q', 'W']

/** One doubtful rally after the other: watch it, one click, the next one starts. */
export function ReviewPanel({ eventId, onClose }: ReviewPanelProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const review = useQuery({
    queryKey: ['review', eventId],
    queryFn: () => reviewApi.event(eventId),
  })
  const allTeams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  // In the order of the score (DE: in der Reihenfolge des Spielstands).
  const teams = [review.data?.team_a_id, review.data?.team_b_id]
    .map((id) => allTeams.data?.find((team) => team.id === id))
    .filter((team): team is Team => !!team)
  // The rally on screen stays until it is answered, also when a corrected action has already
  // taken it off the list.
  // DE: Der gezeigte Ballwechsel bleibt bis zur Antwort, auch wenn eine korrigierte Aktion ihn
  // schon von der Liste genommen hat.
  const [current, setCurrent] = useState<DoubtfulRally | null>(null)
  const [skipped, setSkipped] = useState<string[]>([])
  const [answered, setAnswered] = useState<DoubtfulRally[]>([])

  const open = (review.data?.doubtful ?? []).filter(
    (rally) =>
      !skipped.includes(rally.id) &&
      !answered.some((done) => done.id === rally.id) &&
      rally.id !== current?.id,
  )
  const shown = current ?? open[0] ?? null
  useEffect(() => {
    if (!current && shown) {
      setCurrent(shown)
    }
  }, [current, shown])

  function refresh() {
    for (const key of DERIVED_FROM_RALLIES) {
      void queryClient.invalidateQueries({ queryKey: [key] })
    }
  }
  const answer = useMutation({
    mutationFn: ({ rally, data }: { rally: DoubtfulRally; data: RallyAnswer }) =>
      reviewApi.answer(rally.id, data),
    onSuccess: (_, { rally }) => {
      setAnswered((list) => [...list, rally])
      setCurrent(null)
      refresh()
    },
    onError: () => toast.error(t('review.failed')),
  })
  const last = answered.at(-1)
  const undo = useMutation({
    mutationFn: (rally: DoubtfulRally) => reviewApi.takeBack(rally.id),
    onSuccess: (_, rally) => {
      setAnswered((list) => list.filter((done) => done.id !== rally.id))
      setCurrent(rally)
      refresh()
    },
    onError: () => toast.error(t('review.failed')),
  })
  const busy = answer.isPending || undo.isPending

  const head = (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="ghost" onClick={onClose}>
        <ArrowLeft size={16} />
        {t('review.back')}
      </Button>
      <h2 className="font-semibold">{t('review.title')}</h2>
      {shown && (
        <span className="text-sm tabular-nums text-muted-foreground">
          {t('review.left', { count: open.filter((rally) => rally !== shown).length + 1 })}
        </span>
      )}
      {last && (
        <Button
          size="sm"
          variant="outline"
          className="sm:ml-auto"
          disabled={busy}
          onClick={() => undo.mutate(last)}
        >
          <RotateCcw size={16} />
          {t('review.undo', { no: last.no })}
        </Button>
      )}
    </div>
  )

  let body
  if (review.isPending) {
    body = <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
  } else if (review.isError && !review.data) {
    body = <ErrorState error={review.error} onRetry={() => void review.refetch()} />
  } else if (shown) {
    body = (
      // A new player per video only: the rallies of one video follow without loading.
      // DE: Neuer Player nur je Video: Ballwechsel eines Videos folgen ohne Laden.
      <ReviewRally
        key={shown.video_id}
        eventId={eventId}
        rally={shown}
        teams={teams}
        busy={busy}
        onAnswer={(data) => answer.mutate({ rally: shown, data })}
        onSkip={() => {
          setSkipped((list) => [...list, shown.id])
          setCurrent(null)
        }}
      />
    )
  } else if (skipped.length > 0) {
    body = (
      <EmptyState text={t('review.skipped', { count: skipped.length })}>
        <Button onClick={() => setSkipped([])}>{t('review.toSkipped')}</Button>
      </EmptyState>
    )
  } else {
    body = (
      <EmptyState
        text={
          review.data?.needs_teams
            ? t('review.needsTeams')
            : t('review.done', { count: review.data?.reviewed ?? 0 })
        }
      >
        <Button onClick={onClose}>{t('review.back')}</Button>
      </EmptyState>
    )
  }
  return (
    <div className="mt-4 space-y-3">
      {head}
      {body}
    </div>
  )
}

interface ReviewRallyProps {
  eventId: string
  rally: DoubtfulRally
  teams: Team[]
  busy: boolean
  onAnswer: (data: RallyAnswer) => void
  onSkip: () => void
}

function ReviewRally({ eventId, rally, teams, busy, onAnswer, onSkip }: ReviewRallyProps) {
  const { t } = useTranslation()
  const { video_id: videoId, fps } = rally
  const [{ start, end }] = playSpans([rally], fps)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const playerRef = useRef<PlayerControls>(null)
  const [currentTime, setCurrentTime] = useState(start)
  const [seekTo, setSeekTo] = useState({ t: start, n: 0 })
  const tagging = useActionTagging(videoId, fps, playerRef)
  const { picked, pending } = tagging
  const rallies = useQuery({
    queryKey: ['rallies', videoId],
    queryFn: () => ralliesApi.list(videoId),
  })

  // Stops once at the end of the rally; whoever plays on wants to see what follows.
  // DE: Hält einmal am Ende; wer weiterspielt, will sehen, was folgt.
  const stoppedRef = useRef(false)
  // The player keeps the handler of its first render, so the end comes from a ref.
  // DE: Der Player behält den Handler seines ersten Renders; das Ende kommt daher aus einem Ref.
  const endRef = useRef(end)
  endRef.current = end
  function onTimeChange(time: number) {
    setCurrentTime(time)
    if (time >= endRef.current && !stoppedRef.current && playerRef.current?.playing()) {
      stoppedRef.current = true
      playerRef.current.pause()
    }
  }
  function goTo(time: number) {
    setSeekTo((prev) => ({ t: time, n: prev.n + 1 }))
  }
  function replay() {
    stoppedRef.current = false
    goTo(start)
    playerRef.current?.play()
  }

  // The next rally starts by itself. The focus moves to its heading, so that Enter does not
  // press the button of the last answer again.
  // DE: Der nächste Ballwechsel startet von selbst. Der Fokus geht zur Überschrift, damit
  // Enter nicht noch einmal den Knopf der letzten Antwort drückt.
  const cancelRef = useRef(tagging.cancel)
  cancelRef.current = tagging.cancel
  useEffect(() => {
    cancelRef.current()
    stoppedRef.current = false
    setCurrentTime(start)
    goTo(start)
    playerRef.current?.play()
    headingRef.current?.focus({ preventScroll: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rally.id])

  const guess = teams.find((team) => team.id === rally.point_team_id)
  const locked = busy || pending !== null
  const allRight = () =>
    guess && onAnswer({ verdict: 'point', point_team_id: guess.id, actions_checked: true })

  // No dependencies: the handler must see the current rally.
  // DE: Ohne Abhängigkeiten: der Handler braucht den aktuellen Ballwechsel.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (notForPlayer(event) || event.shiftKey || event.repeat || locked) {
        return
      }
      const team = teams[TEAM_KEYS.findIndex((key) => event.code === `Key${key}`)]
      if (team) {
        onAnswer({ verdict: 'point', point_team_id: team.id })
      } else if (event.key === 'Enter') {
        // A focused button is pressed by Enter itself (DE: fokussierter Knopf reagiert selbst).
        if (event.target instanceof HTMLElement && event.target.closest('button, a, input, summary')) {
          return
        }
        allRight()
      } else if (event.code === 'KeyS') {
        onSkip()
      } else if (event.code === 'KeyR') {
        replay()
      } else {
        return
      }
      event.preventDefault()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  })

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_300px]">
      <div className="min-w-0">
        <VideoPlayer
          videoId={videoId}
          fps={fps}
          onTimeChange={onTimeChange}
          seekTo={seekTo}
          selectedId={picked?.id}
          onPick={tagging.pick}
          controls={playerRef}
        />
      </div>

      <section
        className="space-y-3 self-start rounded-lg border border-border bg-card p-3"
        aria-label={t('review.rally', { no: rally.no })}
      >
        <div>
          <h3
            ref={headingRef}
            tabIndex={-1}
            className="text-lg font-semibold focus-visible:outline-none"
          >
            {t('review.rally', { no: rally.no })}
          </h3>
          <p className="text-sm tabular-nums text-muted-foreground">
            {t('review.set', {
              no: rally.set_no,
              a: rally.points_before[0],
              b: rally.points_before[1],
            })}
          </p>
        </div>
        <div className="space-y-1 text-sm">
          {rally.reasons.map((reason) => (
            <p key={reason}>{t(`review.reason.${reason}`, { team: guess?.name ?? '—' })}</p>
          ))}
          {rally.result && (
            <p className="text-muted-foreground">
              {t('review.landing', { result: t(`rallies.${rally.result}`) })}
            </p>
          )}
        </div>

        <div className="space-y-2" role="group" aria-label={t('review.who')}>
          <p className="text-sm font-medium">{t('review.who')}</p>
          {teams.map((team, index) => (
            <Button
              key={team.id}
              variant="outline"
              className={cn('h-auto min-h-11 w-full justify-start', team === guess && 'border-primary')}
              disabled={locked}
              onClick={() => onAnswer({ verdict: 'point', point_team_id: team.id })}
            >
              {/* Team colours are the owner's data (team library), not UI styling. */}
              <span
                className="h-3 w-3 shrink-0 rounded-full border border-border"
                style={{ backgroundColor: team.color_primary }}
                aria-hidden
              />
              <span className="truncate">{team.name}</span>
              {team === guess && (
                <span className="text-xs font-normal text-muted-foreground">{t('review.guess')}</span>
              )}
              <kbd className="ml-auto font-sans text-xs opacity-70">{TEAM_KEYS[index]}</kbd>
            </Button>
          ))}
          {guess && (
            <Button className="w-full justify-start" disabled={locked} onClick={allRight}>
              <Check size={16} aria-hidden />
              {t('review.allRight')}
              <kbd className="ml-auto font-sans text-xs opacity-70">Enter</kbd>
            </Button>
          )}
        </div>
        {guess && <p className="text-xs text-muted-foreground">{t('review.hint')}</p>}

        <div className="flex flex-wrap gap-2 border-t border-border pt-3">
          <Button size="sm" variant="outline" disabled={locked} onClick={() => onAnswer({ verdict: 'no_point' })}>
            {t('review.noPoint')}
          </Button>
          <Button size="sm" variant="outline" disabled={locked} onClick={() => onAnswer({ verdict: 'not_rally' })}>
            {t('review.notRally')}
          </Button>
          <Button size="sm" variant="ghost" onClick={replay}>
            {t('review.replay')} <kbd className="font-sans text-xs opacity-70">R</kbd>
          </Button>
          <Button size="sm" variant="ghost" disabled={locked} onClick={onSkip}>
            {t('review.skip')} <kbd className="font-sans text-xs opacity-70">S</kbd>
          </Button>
        </div>
      </section>

      <div className="min-w-0 space-y-2 lg:col-span-2">
        {picked && (
          <AssignForm
            key={picked.id}
            videoId={videoId}
            fps={fps}
            currentTime={currentTime}
            info={picked.info}
            onDone={tagging.assigned}
          />
        )}
        <ActionPanel
          eventId={eventId}
          videoId={videoId}
          fps={fps}
          currentTime={currentTime}
          rallies={rallies.data ?? []}
          tagging={tagging}
          onSeek={goTo}
          fullList
        />
      </div>
    </div>
  )
}
