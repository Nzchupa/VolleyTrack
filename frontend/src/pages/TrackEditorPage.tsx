import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'

import { BackButton } from '@/components/BackButton'
import { toast } from 'sonner'

import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { frameAt } from '@/features/player/overlayFrames'
import { VideoPlayer } from '@/features/player/VideoPlayer'
import { JournalPanel } from '@/features/tracks/JournalPanel'
import { mergeCandidates } from '@/features/tracks/mergeCandidates'
import { SplitPanel } from '@/features/tracks/SplitPanel'
import { TrackList } from '@/features/tracks/TrackList'
import { TrackScrubber } from '@/features/tracks/TrackScrubber'
import { teamsApi, tracksApi, videosApi, type TrackInfo } from '@/lib/api'
import { formatNumber } from '@/lib/format'

type Filter = 'all' | 'unassigned' | 'assigned' | 'hidden'

const SHORT_TRACK_S = 1

const isShort = (track: TrackInfo, fps: number) =>
  track.identity == null && (track.frame_to - track.frame_from) / fps < SHORT_TRACK_S

export default function TrackEditorPage() {
  const { eventId, videoId } = useParams<{ eventId: string; videoId: string }>()
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [filter, setFilter] = useState<Filter>('all')
  const [selected, setSelected] = useState<number | null>(null)
  const [teamId, setTeamId] = useState('')
  const [number, setNumber] = useState('')
  const [wholeSlot, setWholeSlot] = useState(true)
  const [moveTo, setMoveTo] = useState('')
  const [showShort, setShowShort] = useState(false)
  const [mergeWith, setMergeWith] = useState('')
  const [currentTime, setCurrentTime] = useState(0)
  const [seekTo, setSeekTo] = useState<{ t: number; n: number } | null>(null)
  const [allPeople, setAllPeople] = useState(false)
  const numberInput = useRef<HTMLInputElement>(null)
  const playerRef = useRef<HTMLDivElement>(null)

  const tracks = useQuery({ queryKey: ['tracks', videoId], queryFn: () => tracksApi.list(videoId!) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const video = useQuery({ queryKey: ['video', videoId], queryFn: () => videosApi.get(videoId!) })

  const selectedTrack = tracks.data?.find((track) => track.track_no === selected)
  const slot = selectedTrack?.identity ?? null

  const assign = useMutation({
    // A slot groups all pieces of one player, so one number covers them all.
    // DE: Ein Slot fasst alle Stücke eines Spielers zusammen; eine Nummer gilt für alle.
    mutationFn: async (): Promise<unknown> =>
      wholeSlot && slot
        ? tracksApi.assignSlot(videoId!, slot, teamId, Number(number))
        : tracksApi.assign(videoId!, selected!, teamId, Number(number)),
    onSuccess: () => {
      refresh()
      toast.success(t('common.saved'))
    },
    onError: (error) => toast.error(error.message),
  })

  const edits = useQuery({
    queryKey: ['track-edits', videoId],
    queryFn: () => tracksApi.edits(videoId!),
  })
  const lastEdit = edits.data?.[edits.data.length - 1]

  const fps = video.data?.fps ?? 25
  const frame = frameAt(currentTime, fps)
  const lastFrame = Math.max(0, Math.round((video.data?.duration_s ?? 0) * fps) - 1)

  function seekFrame(target: number) {
    // The middle of the frame, so that the browser cannot land on its neighbour.
    // DE: Die Mitte des Frames, damit der Browser nicht beim Nachbarn landet.
    const time = (target + 0.5) / fps
    setCurrentTime(time)
    setSeekTo((prev) => ({ t: time, n: (prev?.n ?? 0) + 1 }))
  }

  function select(track: TrackInfo, { seek = true } = {}) {
    setSelected(track.track_no)
    setMergeWith('')
    // What is known already is filled in; a new track keeps the team chosen last.
    // DE: Bekanntes wird eingetragen; ein neuer Track behält das zuletzt gewählte Team.
    setTeamId((prev) => track.team_id ?? prev)
    setNumber(track.number != null ? String(track.number) : '')
    if (seek && (frame < track.frame_from || frame > track.frame_to)) {
      seekFrame(track.frame_from)
    }
  }

  // Stable for the memoized list, whatever the current time is.
  // DE: Stabil für die gemerkte Liste, egal welche Zeit gerade läuft.
  const selectRef = useRef(select)
  selectRef.current = select
  const onSelect = useCallback((track: TrackInfo) => {
    selectRef.current(track)
    playerRef.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  }, [])
  const onMergeWith = useCallback((trackNo: number) => setMergeWith(String(trackNo)), [])

  function refresh() {
    for (const key of ['tracks', 'track-edits', 'overlay', 'positions']) {
      void queryClient.invalidateQueries({ queryKey: [key, videoId] })
    }
  }

  const edit = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: refresh,
    onError: (error) => toast.error(error.message),
  })

  // Deleted (and referee) tracks are hidden; they only show under their own
  // filter so they can be restored. Before, a deleted track looked unchanged.
  const allVisible = (tracks.data ?? []).filter((track) => !track.hidden || filter === 'hidden')
  const shortCount = allVisible.filter((track) => isShort(track, fps)).length
  // Kept between renders: the page renders on every time update of the video.
  // DE: Zwischen Rendern behalten: die Seite rendert bei jedem Zeit-Update des Videos.
  const filtered = useMemo(
    () =>
      (tracks.data ?? [])
        .filter((track) => {
          // Fragments under a second without a slot are mostly noise; hidden unless asked.
          // DE: Fragmente unter einer Sekunde ohne Slot sind meist Rauschen; standardmäßig aus.
          if (!showShort && filter !== 'hidden' && isShort(track, fps)) return false
          if (filter === 'hidden') return track.hidden
          if (track.hidden) return false
          if (filter === 'unassigned') return track.number == null
          if (filter === 'assigned') return track.number != null
          return true
        })
        // Pieces of one slot next to each other, in time order.
        // DE: Stücke eines Slots nebeneinander, zeitlich sortiert.
        // Slots first (A1…B6), then tracks without a slot; '~' sorted before letters in 'uk'.
        // DE: Zuerst Slots (A1…B6), dann Tracks ohne Slot.
        .sort((a, b) => {
          if ((a.identity == null) !== (b.identity == null)) {
            return a.identity == null ? 1 : -1
          }
          if (a.identity && b.identity && a.identity !== b.identity) {
            return a.identity.localeCompare(b.identity, 'uk', { numeric: true })
          }
          return a.frame_from - b.frame_from
        }),
    [tracks.data, filter, showShort, fps],
  )

  const canAssign = selected != null && Boolean(teamId) && Boolean(number) && !assign.isPending

  const candidates = useMemo(
    () =>
      selectedTrack
        ? mergeCandidates(
            selectedTrack,
            (tracks.data ?? []).filter((track) => showShort || !isShort(track, fps)),
          )
        : [],
    [selectedTrack, tracks.data, showShort, fps],
  )
  const mergeable = useMemo(
    () => new Set(candidates.map((candidate) => candidate.track.track_no)),
    [candidates],
  )
  const mergeTarget = candidates.find((c) => String(c.track.track_no) === mergeWith)?.track

  const canSplit =
    selectedTrack != null && frame > selectedTrack.frame_from && frame <= selectedTrack.frame_to

  function split(at: number) {
    if (selectedTrack) {
      edit.mutate(() => tracksApi.split(videoId!, selectedTrack.track_no, at))
    }
  }
  function merge() {
    if (selectedTrack && mergeTarget) {
      const nos = [selectedTrack.track_no, mergeTarget.track_no]
      edit.mutate(() => tracksApi.merge(videoId!, nos))
    }
  }
  function hide() {
    if (selected != null) {
      edit.mutate(() => tracksApi.delete(videoId!, selected))
    }
  }
  function undoLast() {
    if (lastEdit) {
      edit.mutate(() => tracksApi.undoLast(videoId!))
    }
  }

  /** Shortcuts of docs/DESIGN.md §7; false when the key means nothing here. */
  function runShortcut(event: KeyboardEvent): boolean {
    if (event.ctrlKey || event.metaKey) {
      if (event.code !== 'KeyZ' || event.shiftKey || event.altKey) return false
      if (!edit.isPending) undoLast()
      return true
    }
    if (event.altKey || event.shiftKey || selected == null) return false
    if (event.code === 'KeyA') {
      numberInput.current?.focus()
      numberInput.current?.select()
      return true
    }
    if (edit.isPending) return false
    if (event.code === 'KeyS' && canSplit) split(frame)
    else if (event.code === 'KeyM' && mergeTarget) merge()
    else if (event.key === 'Delete') hide()
    else return false
    return true
  }

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      // Form fields and buttons keep their own keys: arrows change a select, Enter presses
      // the focused button. Only Enter in the number field assigns.
      // DE: Felder und Buttons behalten ihre Tasten; nur Enter im Nummernfeld ordnet zu.
      const target = event.target instanceof HTMLElement ? event.target : null
      const inField =
        target?.closest('input, select, textarea, button:not([data-track-row]), a') != null
      if (event.key === 'Enter' && target === numberInput.current && canAssign) {
        event.preventDefault()
        assign.mutate()
        // Leaves the field, so that ↓ goes on to the next track.
        // DE: Verlässt das Feld, damit ↓ zum nächsten Track geht.
        numberInput.current?.blur()
      }
      const typing = target?.closest('input:not([type=checkbox]), select, textarea') != null
      if (typing || document.querySelector('[role=dialog]')) {
        return
      }
      // By key position, so the shortcuts also work with a Ukrainian layout.
      // DE: Nach Tastenposition, damit die Kürzel auch mit ukrainischem Layout gehen.
      if (runShortcut(event)) {
        event.preventDefault()
        return
      }
      if (inField || filtered.length === 0) {
        return
      }
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault()
        const index = filtered.findIndex((track) => track.track_no === selected)
        const next =
          event.key === 'ArrowDown'
            ? Math.min(filtered.length - 1, index + 1)
            : Math.max(0, index - 1)
        select(filtered[next])
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  })

  return (
    <div>
      <BackButton fallback={`/events/${eventId}`} />
      <h1 className="text-2xl font-bold md:text-3xl">{t('editor.title')}</h1>
      <p className="mt-1 max-w-prose text-muted-foreground">{t('editor.intro')}</p>

      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div ref={playerRef} className="min-w-0 scroll-mt-4 space-y-3">
          <VideoPlayer
            videoId={videoId!}
            fps={fps}
            onTimeChange={setCurrentTime}
            seekTo={seekTo}
            // A track without a slot may be someone off the court, hidden by default.
            // DE: Ein Track ohne Slot kann jemand außerhalb des Feldes sein, sonst verborgen.
            allPeople={allPeople || (selectedTrack != null && slot == null)}
            onAllPeopleChange={setAllPeople}
            selectedId={selected != null ? String(selected) : null}
            onPick={(picked) => {
              const track = tracks.data?.find((item) => String(item.track_no) === picked?.id)
              if (track) {
                select(track, { seek: false })
              }
            }}
          />
          <TrackScrubber
            frame={frame}
            lastFrame={lastFrame}
            track={selectedTrack}
            onChange={seekFrame}
          />
          <p className="hidden text-xs text-muted-foreground lg:block">{t('editor.keysHint')}</p>
          <div className="grid gap-x-6 gap-y-3 rounded-md border border-border bg-card p-3 sm:grid-cols-2">
            <div className="text-sm font-medium sm:col-span-2">
              {selectedTrack
                ? t('editor.selected', {
                    label: selectedTrack.identity ?? '—',
                    no: selectedTrack.track_no,
                  })
                : t('editor.selectHint')}
            </div>
            <div className="space-y-3">
              {/* Nothing to fill in before a player is picked.
                  DE: Vor der Auswahl eines Spielers gibt es nichts auszufüllen. */}
              {selectedTrack && (
                <>
                  <div className="space-y-2">
                    <Label htmlFor="editor-team">{t('editor.team')}</Label>
                    <Select id="editor-team" value={teamId} onChange={(event) => setTeamId(event.target.value)}>
                      <option value="">—</option>
                      {teams.data?.map((team) => (
                        <option key={team.id} value={team.id}>
                          {team.name}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="editor-number">{t('editor.number')}</Label>
                    <Input
                      id="editor-number"
                      ref={numberInput}
                      type="number"
                      min={1}
                      value={number}
                      onChange={(event) => setNumber(event.target.value)}
                    />
                  </div>
                  {slot && (
                    <label className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={wholeSlot}
                        onChange={(event) => setWholeSlot(event.target.checked)}
                      />
                      {t('editor.wholeSlot', { slot })}
                    </label>
                  )}
                  <Button
                    className="w-full"
                    disabled={!canAssign}
                    onClick={() => assign.mutate()}
                  >
                    {t('editor.assign')}
                  </Button>

                  <div className="space-y-2">
                    <Label htmlFor="editor-slot">{t('editor.moveToSlot')}</Label>
                    <div className="flex gap-2">
                      <Input
                        id="editor-slot"
                        value={moveTo}
                        maxLength={8}
                        placeholder="A3"
                        onChange={(event) => setMoveTo(event.target.value.toUpperCase())}
                      />
                      <Button
                        variant="outline"
                        disabled={selected == null || !moveTo.trim()}
                        onClick={() => {
                          edit.mutate(() => tracksApi.setIdentity(videoId!, selected!, moveTo.trim()))
                          setMoveTo('')
                        }}
                      >
                        {t('editor.move')}
                      </Button>
                    </div>
                  </div>

                  <Button
                    variant="outline"
                    className="w-full"
                    disabled={!selectedTrack || edit.isPending}
                    onClick={
                      selectedTrack?.hidden
                        ? () => edit.mutate(() => tracksApi.restore(videoId!, selectedTrack.track_no))
                        : hide
                    }
                  >
                    {t(selectedTrack?.hidden ? 'editor.restore' : 'editor.delete')}
                  </Button>
                </>
              )}
              <Button
                variant="outline"
                className="w-full"
                disabled={!lastEdit || edit.isPending}
                onClick={undoLast}
              >
                {lastEdit
                  ? t('editor.undoLast', { action: t(`editor.op.${lastEdit.op}`) })
                  : t('editor.undo')}
              </Button>
            </div>
            <div className="space-y-3">
              {selectedTrack && (
                <div className="space-y-2">
                  <Label htmlFor="merge-with">{t('editor.mergeWith')}</Label>
                  <Select
                    id="merge-with"
                    value={mergeTarget ? mergeWith : ''}
                    onChange={(event) => setMergeWith(event.target.value)}
                  >
                    <option value="">
                      {candidates.length > 0 ? '—' : t('editor.mergeNone')}
                    </option>
                    {candidates.map(({ track, gap }) => (
                      <option key={track.track_no} value={track.track_no}>
                        {[track.identity, track.number != null && `№${track.number}`, `#${track.track_no}`]
                          .filter(Boolean)
                          .join(' ')}
                        {' · '}
                        {t(gap > 0 ? 'editor.mergeAfter' : 'editor.mergeBefore', {
                          time: formatNumber(Math.abs(gap) / fps, 1),
                        })}
                      </option>
                    ))}
                  </Select>
                  {mergeTarget && (
                    <img
                      src={`/api/tracks/${mergeTarget.id}/thumb`}
                      alt=""
                      className="h-28 w-full rounded bg-muted object-contain"
                    />
                  )}
                  <Button
                    variant="outline"
                    className="w-full"
                    disabled={!mergeTarget || edit.isPending}
                    onClick={merge}
                  >
                    {t('editor.merge')}
                  </Button>
                </div>
              )}

              {selectedTrack && selectedTrack.frame_to > selectedTrack.frame_from && (
                <SplitPanel
                  track={selectedTrack}
                  fps={fps}
                  disabled={edit.isPending}
                  frame={frame}
                  onFrameChange={seekFrame}
                  onSplit={split}
                />
              )}
            </div>
          </div>
          <JournalPanel
            edits={edits.data ?? []}
            teams={teams.data ?? []}
            fps={fps}
            disabled={edit.isPending}
            onUndo={(id) => edit.mutate(() => tracksApi.undo(id))}
          />
        </div>

        {/* The list scrolls on its own beside the video, so the video stays in view.
            DE: Die Liste scrollt neben dem Video für sich, das Video bleibt sichtbar. */}
        <div className="min-w-0 self-start lg:sticky lg:top-4 lg:max-h-[calc(100vh-2rem)] lg:overflow-y-auto">
          <div className="mb-2 flex flex-wrap gap-2">
            {(['all', 'unassigned', 'assigned', 'hidden'] as const).map((value) => (
              <button
                key={value}
                type="button"
                onClick={() => setFilter(value)}
                className={
                  filter === value
                    ? 'rounded-full bg-primary px-3 py-1 text-sm text-primary-foreground'
                    : 'rounded-full bg-secondary px-3 py-1 text-sm'
                }
              >
                {t(`editor.filter.${value}`)}
              </button>
            ))}
          </div>

          <div className="space-y-1">
            {tracks.isPending && <p className="text-muted-foreground">{t('common.loading')}</p>}
            {tracks.isError && (
              <ErrorState error={tracks.error} onRetry={() => void tracks.refetch()} />
            )}
            <TrackList
              tracks={filtered}
              fps={fps}
              selected={selected}
              mergeable={mergeable}
              mergeWith={mergeTarget?.track_no ?? null}
              onSelect={onSelect}
              onMergeWith={onMergeWith}
            />
            {filter !== 'hidden' && shortCount > 0 && (
              <Button variant="ghost" size="sm" onClick={() => setShowShort((value) => !value)}>
                {showShort
                  ? t('editor.hideShort')
                  : t('editor.showShort', { count: shortCount })}
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
