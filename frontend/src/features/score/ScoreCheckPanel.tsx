import { useEffect, useRef, useState, type FormEvent } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Check, RotateCcw } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { frameAt } from '@/features/player/overlayFrames'
import { VideoPlayer, type PlayerControls } from '@/features/player/VideoPlayer'
import {
  ralliesApi,
  reviewApi,
  scoreCheckApi,
  teamsApi,
  type RallyAnswer,
  type ScoreCheck,
  type ScorePlace,
  type SetCheck,
  type Team,
} from '@/lib/api'
import { formatClock } from '@/lib/format'
import { cn } from '@/lib/utils'

import { listPlaces, pointsOff, readScore, type ListedPlace, type ScoreRow } from './scoreCheck'
import { DERIVED_FROM_RALLIES } from './useRallyUpdate'

const MAX_SETS = 5
// Some air before the moment, to see who goes to serve (DE: etwas Vorlauf bis zum Aufschlag).
const LEAD_S = 1

interface ScoreCheckPanelProps {
  eventId: string
  onClose: () => void
  /** Opens a video in the player at a time in seconds. */
  onWatch: (videoId: string, time: number) => void
}

type Change =
  | { kind: 'answer'; rallyId: string; data: RallyAnswer }
  | { kind: 'add'; place: ScorePlace; start: number; end: number; teamId: string }

/** Real score of the sets beside the counted one, and the places where a point may be lost. */
export function ScoreCheckPanel({ eventId, onClose, onWatch }: ScoreCheckPanelProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const check = useQuery({
    queryKey: ['score-check', eventId],
    queryFn: () => scoreCheckApi.event(eventId),
  })
  const allTeams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const teams = [check.data?.team_a_id, check.data?.team_b_id]
    .map((id) => allTeams.data?.find((team) => team.id === id))
    .filter((team): team is Team => !!team)

  const [selected, setSelected] = useState<string | null>(null)
  const [skipped, setSkipped] = useState<string[]>([])
  const [showAll, setShowAll] = useState(false)
  const { first, rest } = listPlaces(check.data?.sets ?? [], skipped)
  const listed = showAll ? [...first, ...rest] : first
  const current = listed.find(({ place }) => place.id === selected) ?? listed[0]
  // The place on the screen stays when a recomputation puts another one first, or marks set in
  // it would be lost.
  // DE: Die gezeigte Stelle bleibt, auch wenn eine Neuberechnung eine andere nach vorn bringt;
  // sonst gingen gesetzte Markierungen verloren.
  const shownId = current?.place.id ?? null
  useEffect(() => setSelected(shownId), [shownId])
  // Undo of the answers given here, the last one first to go.
  // DE: Rückgängig für die hier gegebenen Antworten, die letzte zuerst.
  const [undos, setUndos] = useState<(() => Promise<unknown>)[]>([])

  // Waits for the new comparison, so an answered place never shows up again in between.
  // DE: Wartet auf den neuen Vergleich, damit eine beantwortete Stelle nicht kurz wiederkommt.
  async function refresh() {
    for (const key of DERIVED_FROM_RALLIES) {
      if (key !== 'score-check') {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
    }
    await queryClient.invalidateQueries({ queryKey: ['score-check', eventId] })
  }
  const failed = () => toast.error(t('scoreCheck.failed'))

  const save = useMutation({
    mutationFn: (sets: [number, number][]) => scoreCheckApi.save(eventId, sets),
    onSuccess: (data) => {
      queryClient.setQueryData(['score-check', eventId], data)
      setSelected(null)
      setSkipped([])
    },
    onError: failed,
  })
  const moveSets = useMutation({
    mutationFn: () => scoreCheckApi.moveSets(eventId),
    onSuccess: refresh,
    onError: failed,
  })
  const change = useMutation({
    mutationFn: async (data: Change): Promise<() => Promise<unknown>> => {
      if (data.kind === 'answer') {
        await reviewApi.answer(data.rallyId, data.data)
        return () => reviewApi.takeBack(data.rallyId)
      }
      const added = await ralliesApi.create(data.place.video_id, data.start, data.end, data.teamId)
      return () => ralliesApi.remove(added.id)
    },
    onSuccess: async (undo) => {
      setUndos((list) => [...list, undo])
      await refresh()
      setSelected(null)
    },
    onError: failed,
  })
  const takeBack = useMutation({
    mutationFn: (undo: () => Promise<unknown>) => undo(),
    onSuccess: async () => {
      setUndos((list) => list.slice(0, -1))
      await refresh()
      setSelected(null)
    },
    onError: failed,
  })
  const busy = save.isPending || moveSets.isPending || change.isPending || takeBack.isPending
  const lastUndo = undos.at(-1)

  const head = (
    <div className="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="ghost" onClick={onClose}>
        <ArrowLeft size={16} />
        {t('scoreCheck.back')}
      </Button>
      <h2 className="font-semibold">{t('scoreCheck.title')}</h2>
      {lastUndo && (
        <Button
          size="sm"
          variant="outline"
          className="sm:ml-auto"
          disabled={busy}
          onClick={() => takeBack.mutate(lastUndo)}
        >
          <RotateCcw size={16} />
          {t('scoreCheck.undo')}
        </Button>
      )}
    </div>
  )

  if (check.isPending || allTeams.isPending) {
    return (
      <div className="mt-4 space-y-3">
        {head}
        <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
      </div>
    )
  }
  if (!check.data) {
    return (
      <div className="mt-4 space-y-3">
        {head}
        <ErrorState error={check.error} onRetry={() => void check.refetch()} />
      </div>
    )
  }
  if (check.data.needs_teams || teams.length < 2 || check.data.rallies === 0) {
    const missing = check.data.rallies === 0 && !check.data.needs_teams ? 'noRallies' : 'needsTeams'
    return (
      <div className="mt-4 space-y-3">
        {head}
        <EmptyState text={t(`scoreCheck.${missing}`)}>
          <Button onClick={onClose}>{t('scoreCheck.back')}</Button>
        </EmptyState>
      </div>
    )
  }

  const { sets, real } = check.data

  return (
    <div className="mt-4 space-y-4">
      {head}
      <ScoreForm
        // Teams swapped or another set entered: start from what is stored.
        // DE: Teams getauscht oder anderer Satz: vom Gespeicherten ausgehen.
        key={JSON.stringify(real)}
        real={real}
        sets={sets}
        teams={teams}
        busy={busy}
        onSave={(values) => save.mutate(values)}
      />
      {check.data.borders_differ && (
        <Borders check={check.data} busy={busy} onMove={() => moveSets.mutate()} />
      )}
      {real.length > 0 && pointsOff(sets) === 0 && !check.data.borders_differ && (
        <p className="flex items-center gap-2 text-sm font-medium text-accent-text">
          <Check size={16} aria-hidden />
          {t('scoreCheck.allDone')}
        </p>
      )}
      {current && (
        <Place
          key={`${current.place.id}:${current.place.frame_start}`}
          listed={current}
          teams={teams}
          busy={busy}
          onChange={(data) => change.mutate(data)}
          onSkip={() => {
            setSkipped((list) => [...list, current.place.id])
            setSelected(null)
          }}
          onWatch={onWatch}
        />
      )}
      {pointsOff(sets) > 0 && (
        <section className="space-y-2" aria-label={t('scoreCheck.places')}>
          {listed.length > 0 && (
            <>
              <h3 className="font-semibold">{t('scoreCheck.places')}</h3>
              <p className="text-sm text-muted-foreground">{t('scoreCheck.placesHint')}</p>
              <ul className="space-y-1">
                {listed.map((item) => (
                  <li key={item.place.id}>
                    <PlaceButton
                      listed={item}
                      chosen={item === current}
                      onClick={() => setSelected(item.place.id)}
                    />
                  </li>
                ))}
              </ul>
            </>
          )}
          {!showAll && rest.length > 0 && (
            <Button size="sm" variant="outline" onClick={() => setShowAll(true)}>
              {t('scoreCheck.more', { count: rest.length })}
            </Button>
          )}
          {listed.length === 0 && (showAll || rest.length === 0) && (
            <p className="text-sm text-muted-foreground">{t('scoreCheck.noPlaces')}</p>
          )}
          {skipped.length > 0 && (
            <Button size="sm" variant="ghost" onClick={() => setSkipped([])}>
              {t('scoreCheck.again')}
            </Button>
          )}
        </section>
      )}
    </div>
  )
}

interface ScoreFormProps {
  real: [number, number][]
  sets: SetCheck[]
  teams: Team[]
  busy: boolean
  onSave: (sets: [number, number][]) => void
}

function ScoreForm({ real, sets, teams, busy, onSave }: ScoreFormProps) {
  const { t } = useTranslation()
  const [rows, setRows] = useState<ScoreRow[]>(() =>
    real.length > 0 ? real.map(([a, b]) => [String(a), String(b)]) : [['', '']],
  )
  const [incomplete, setIncomplete] = useState(false)

  function type(row: number, column: 0 | 1, value: string) {
    setIncomplete(false)
    setRows((list) =>
      list.map((old, index) => {
        if (index !== row) {
          return old
        }
        const next: ScoreRow = [...old]
        next[column] = value.replace(/\D/g, '').slice(0, 2)
        return next
      }),
    )
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    const values = readScore(rows)
    if (!values || (values.length === 0 && real.length === 0)) {
      setIncomplete(true)
    } else {
      onSave(values)
    }
  }

  return (
    <form onSubmit={submit} className="space-y-3 rounded-lg border border-border bg-card p-3" noValidate>
      <p className="max-w-prose text-sm text-muted-foreground">{t('scoreCheck.intro')}</p>
      <div className="grid grid-cols-[3rem_minmax(0,1fr)_0.5rem_minmax(0,1fr)] items-center gap-2 sm:grid-cols-[3rem_7rem_0.5rem_7rem_minmax(0,1fr)]">
        <span />
        {teams.map((team, index) => (
          <span
            key={team.id}
            className={cn('truncate text-center text-sm font-medium', index === 1 && 'col-start-4')}
            title={team.name}
          >
            {team.name}
          </span>
        ))}
        <span className="hidden sm:block" />
        {rows.map((row, index) => (
          <SetRow
            key={index}
            no={index + 1}
            row={row}
            teams={teams}
            // Typed but not compared yet: the old result would mislead.
            // DE: Getippt, aber noch nicht verglichen: das alte Ergebnis würde täuschen.
            result={sets.find(
              (set) => set.set_no === index + 1 && set.real.map(String).join() === row.join(),
            )}
            onType={(column, value) => type(index, column, value)}
          />
        ))}
      </div>
      {incomplete && (
        <p role="alert" className="text-sm text-destructive">
          {t('scoreCheck.incomplete')}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={busy}>
          {t('scoreCheck.save')}
        </Button>
        {rows.length < MAX_SETS && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setRows((list) => [...list, ['', '']])}
          >
            {t('scoreCheck.addSet')}
          </Button>
        )}
        {rows.length > 1 && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            onClick={() => setRows((list) => list.slice(0, -1))}
          >
            {t('scoreCheck.removeSet')}
          </Button>
        )}
      </div>
    </form>
  )
}

interface SetRowProps {
  no: number
  row: ScoreRow
  teams: Team[]
  result: SetCheck | undefined
  onType: (column: 0 | 1, value: string) => void
}

function SetRow({ no, row, teams, result, onType }: SetRowProps) {
  const { t } = useTranslation()
  const field = (column: 0 | 1) => (
    <Input
      inputMode="numeric"
      autoComplete="off"
      className="text-center tabular-nums"
      aria-label={t('scoreCheck.points', { no, team: teams[column].name })}
      value={row[column]}
      onChange={(event) => onType(column, event.target.value)}
    />
  )
  const off = result
    ? (['missing', 'surplus'] as const).flatMap((key) =>
        teams.flatMap((team, index) =>
          result[key][index] > 0
            ? [t(`scoreCheck.${key}`, { team: team.name, count: result[key][index] })]
            : [],
        ),
      )
    : []
  return (
    <>
      <span className="text-sm">{t('scoreCheck.set', { no })}</span>
      {field(0)}
      <span aria-hidden>:</span>
      {field(1)}
      <span className="col-span-4 text-sm sm:col-span-1 sm:pl-2">
        {result && (
          <>
            <span className="tabular-nums">
              {t('scoreCheck.counted', { a: result.counted[0], b: result.counted[1] })}
            </span>
            {', '}
            <span className={off.length > 0 ? 'text-warning' : 'text-accent-text'}>
              {off.length > 0 ? off.join(', ') : t('scoreCheck.agrees')}
            </span>
          </>
        )}
      </span>
    </>
  )
}

function Borders({ check, busy, onMove }: { check: ScoreCheck; busy: boolean; onMove: () => void }) {
  const { t } = useTranslation()
  return (
    <div className="space-y-2 rounded-lg border border-border bg-card p-3 text-sm">
      <p>{t('scoreCheck.borders')}</p>
      <ul className="list-disc pl-5">
        {check.set_starts.map((start) => (
          <li key={start.rally_no}>
            {t('scoreCheck.borderAt', { no: start.rally_no, time: formatClock(start.start_s) })}
          </li>
        ))}
        {check.set_starts.length === 0 && <li>{t('scoreCheck.borderNone')}</li>}
      </ul>
      <Button size="sm" disabled={busy} onClick={onMove}>
        {t('scoreCheck.moveBorders')}
      </Button>
    </div>
  )
}

/** Where the moment to look at begins, in seconds. */
const momentOf = (place: ScorePlace) => (place.found ?? place).frame_start / place.fps

function usePlaceTitle() {
  const { t } = useTranslation()
  return (place: ScorePlace) =>
    place.kind === 'missed' && place.rally_no === null
      ? t('scoreCheck.kind.missedFirst')
      : t(`scoreCheck.kind.${place.kind}`, { no: place.rally_no })
}

interface PlaceButtonProps {
  listed: ListedPlace
  chosen: boolean
  onClick: () => void
}

function PlaceButton({ listed: { setNo, place }, chosen, onClick }: PlaceButtonProps) {
  const { t } = useTranslation()
  const title = usePlaceTitle()
  return (
    <button
      type="button"
      aria-pressed={chosen}
      onClick={onClick}
      className={cn(
        'flex min-h-11 w-full flex-wrap items-center gap-x-3 gap-y-0.5 rounded-md border px-3 py-2 text-left text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
        chosen ? 'border-primary bg-secondary' : 'border-border hover:bg-accent',
      )}
    >
      <span className="font-medium">{title(place)}</span>
      <span className="tabular-nums text-muted-foreground">
        {t('scoreCheck.at', {
          set: setNo,
          a: place.points_before[0],
          b: place.points_before[1],
          time: formatClock(momentOf(place)),
        })}
      </span>
      <span
        className={cn(
          'sm:ml-auto',
          place.level === 'high' ? 'text-accent-text' : 'text-muted-foreground',
        )}
      >
        {t(`scoreCheck.level.${place.level}`)}
      </span>
    </button>
  )
}

interface PlaceProps {
  listed: ListedPlace
  teams: Team[]
  busy: boolean
  onChange: (data: Change) => void
  onSkip: () => void
  onWatch: (videoId: string, time: number) => void
}

/** One place: watch it, then say what really happened. */
function Place({ listed: { setNo, place }, teams, busy, onChange, onSkip, onWatch }: PlaceProps) {
  const { t } = useTranslation()
  const title = usePlaceTitle()
  const { fps } = place
  const from = Math.max(0, momentOf(place) - LEAD_S)
  const playerRef = useRef<PlayerControls>(null)
  const [currentTime, setCurrentTime] = useState(from)
  const [seekTo, setSeekTo] = useState({ t: from, n: 0 })
  const [start, setStart] = useState(place.found?.frame_start ?? null)
  const [end, setEnd] = useState(place.found?.frame_end ?? null)

  function replay() {
    setSeekTo((prev) => ({ t: from, n: prev.n + 1 }))
    playerRef.current?.play()
  }
  // Stops once where the place ends; whoever plays on wants to see what follows.
  // DE: Hält einmal am Ende der Stelle; wer weiterspielt, will sehen, was folgt.
  const stopped = useRef(false)
  const until = place.frame_end / fps + LEAD_S
  function onTimeChange(time: number) {
    setCurrentTime(time)
    if (time >= until && !stopped.current && playerRef.current?.playing()) {
      stopped.current = true
      playerRef.current.pause()
    }
  }
  // Only for a place chosen in the list below the picture, which may be out of sight.
  // DE: Für eine in der Liste darunter gewählte Stelle; das Bild kann außer Sicht sein.
  const headingRef = useRef<HTMLHeadingElement>(null)
  const boxRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (document.activeElement?.closest('ul')) {
      boxRef.current?.scrollIntoView?.({ block: 'nearest' })
      headingRef.current?.focus({ preventScroll: true })
    }
  }, [])

  const missed = place.kind === 'missed'
  const playhead = frameAt(currentTime, fps)
  const inside = playhead >= place.frame_start && playhead <= place.frame_end
  const marked = start !== null && end !== null && end > start
  const owner = teams.find((team) => team.id === place.team_id)
  const taken = place.kind === 'winner' || place.kind === 'extra'

  function won(team: Team) {
    if (!missed && place.rally_id) {
      onChange({
        kind: 'answer',
        rallyId: place.rally_id,
        data: { verdict: 'point', point_team_id: team.id },
      })
    } else if (marked) {
      onChange({ kind: 'add', place, start, end, teamId: team.id })
    }
  }
  const clock = (frame: number | null) => (frame === null ? '—' : formatClock(frame / fps))

  return (
    <div ref={boxRef} className="grid scroll-mt-4 gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
      <div className="min-w-0">
        {place.media_deleted ? (
          <p className="rounded-lg border border-dashed border-border p-6 text-center text-sm text-muted-foreground">
            {t('scoreCheck.mediaDeleted')}
          </p>
        ) : (
          <VideoPlayer
            key={place.video_id}
            videoId={place.video_id}
            fps={fps}
            onTimeChange={onTimeChange}
            seekTo={seekTo}
            controls={playerRef}
          />
        )}
      </div>
      <section
        className="space-y-3 self-start rounded-lg border border-border bg-card p-3 text-sm"
        aria-label={title(place)}
      >
        <div>
          <h3 ref={headingRef} tabIndex={-1} className="text-lg font-semibold focus-visible:outline-none">
            {title(place)}
          </h3>
          <p className="tabular-nums text-muted-foreground">
            {t('scoreCheck.at', {
              set: setNo,
              a: place.points_before[0],
              b: place.points_before[1],
              time: formatClock(momentOf(place)),
            })}
          </p>
        </div>
        <div className="space-y-1">
          {place.reasons.map((reason) => (
            <p key={reason}>{t(`scoreCheck.reason.${reason}`)}</p>
          ))}
          {taken && owner && <p>{t('scoreCheck.hasPoint', { team: owner.name })}</p>}
        </div>

        {missed && (
          <div className="space-y-2">
            <p className="text-muted-foreground">
              {t(place.found ? 'scoreCheck.foundHint' : 'scoreCheck.markHint')}
            </p>
            <div className="grid grid-cols-2 gap-2">
              <Button
                size="sm"
                variant="outline"
                disabled={busy || !inside}
                onClick={() => setStart(playhead)}
              >
                {t('scoreCheck.startHere')}
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy || !inside}
                onClick={() => setEnd(playhead)}
              >
                {t('scoreCheck.endHere')}
              </Button>
            </div>
            <p className="tabular-nums">
              {t('scoreCheck.start')}: {clock(start)}, {t('scoreCheck.end').toLowerCase()}: {clock(end)}
            </p>
          </div>
        )}

        {place.kind === 'long' ? (
          <div className="space-y-2">
            <p className="text-muted-foreground">{t('scoreCheck.splitHint')}</p>
            <Button
              variant="outline"
              className="w-full"
              onClick={() => onWatch(place.video_id, place.frame_start / fps)}
            >
              {t('scoreCheck.openVideo')}
            </Button>
          </div>
        ) : (
          <div className="space-y-2" role="group" aria-label={t('scoreCheck.whoWon')}>
            <p className="font-medium">{t('scoreCheck.whoWon')}</p>
            {teams.map((team) => (
              <Button
                key={team.id}
                variant="outline"
                className="h-auto min-h-11 w-full justify-start"
                disabled={busy || (missed && !marked)}
                onClick={() => won(team)}
              >
                {/* Team colours are the owner's data (team library), not UI styling. */}
                <span
                  className="h-3 w-3 shrink-0 rounded-full border border-border"
                  style={{ backgroundColor: team.color_primary }}
                  aria-hidden
                />
                <span className="truncate">{team.name}</span>
                {!taken && team === owner && (
                  <span className="text-xs font-normal text-muted-foreground">
                    {t('scoreCheck.guess')}
                  </span>
                )}
              </Button>
            ))}
          </div>
        )}

        <div className="flex flex-wrap gap-2 border-t border-border pt-3">
          {!missed && place.kind !== 'long' && place.rally_id && (
            <>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() =>
                  onChange({ kind: 'answer', rallyId: place.rally_id!, data: { verdict: 'no_point' } })
                }
              >
                {t('review.noPoint')}
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() =>
                  onChange({ kind: 'answer', rallyId: place.rally_id!, data: { verdict: 'not_rally' } })
                }
              >
                {t('review.notRally')}
              </Button>
            </>
          )}
          {!place.media_deleted && (
            <Button size="sm" variant="ghost" onClick={replay}>
              {t('scoreCheck.replay')}
            </Button>
          )}
          <Button size="sm" variant={missed ? 'outline' : 'ghost'} disabled={busy} onClick={onSkip}>
            {t(missed ? 'scoreCheck.nothing' : 'scoreCheck.skip')}
          </Button>
        </div>
      </section>
    </div>
  )
}
