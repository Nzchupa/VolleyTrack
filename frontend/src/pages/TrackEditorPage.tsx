import { useEffect, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'

import { BackButton } from '@/components/BackButton'
import { toast } from 'sonner'

import { ErrorState } from '@/components/ErrorState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { mergeCandidates } from '@/features/tracks/mergeCandidates'
import { SplitPanel } from '@/features/tracks/SplitPanel'
import { teamsApi, tracksApi, videosApi, type TrackInfo } from '@/lib/api'

type Filter = 'all' | 'unassigned' | 'assigned' | 'hidden'

const SHORT_TRACK_S = 1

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
  const numberInput = useRef<HTMLInputElement>(null)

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
      setNumber('')
    },
    onError: (error) => toast.error(error.message),
  })

  const edits = useQuery({
    queryKey: ['track-edits', videoId],
    queryFn: () => tracksApi.edits(videoId!),
  })
  const lastEdit = edits.data?.[edits.data.length - 1]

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
  const fpsForFilter = video.data?.fps ?? 25
  const isShort = (track: TrackInfo) =>
    track.identity == null && (track.frame_to - track.frame_from) / fpsForFilter < SHORT_TRACK_S
  const allVisible = (tracks.data ?? []).filter((track) => !track.hidden || filter === 'hidden')
  const shortCount = allVisible.filter(isShort).length
  const filtered = (tracks.data ?? [])
    .filter((track) => {
      // Fragments under a second without a slot are mostly noise; hidden unless asked.
      // DE: Fragmente unter einer Sekunde ohne Slot sind meist Rauschen; standardmäßig aus.
      if (!showShort && filter !== 'hidden' && isShort(track)) return false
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
    })

  const canAssign = selected != null && Boolean(teamId) && Boolean(number) && !assign.isPending

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      // Form fields and buttons keep their own keys: arrows change a select, Enter presses
      // the focused button. Only Enter in the number field assigns.
      // DE: Felder und Buttons behalten ihre Tasten; nur Enter im Nummernfeld ordnet zu.
      const target = event.target instanceof HTMLElement ? event.target : null
      const inField = target?.closest('input, select, textarea, button, a') != null
      if (event.key === 'Enter' && target === numberInput.current && canAssign) {
        event.preventDefault()
        assign.mutate()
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
        setSelected(filtered[next].track_no)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [filtered, selected, canAssign, assign])

  const fps = video.data?.fps ?? 25
  const candidates = selectedTrack
    ? mergeCandidates(
        selectedTrack,
        (tracks.data ?? []).filter((track) => showShort || !isShort(track)),
      )
    : []
  const mergeTarget = candidates.find((c) => String(c.track.track_no) === mergeWith)?.track

  return (
    <div>
      <BackButton fallback={`/events/${eventId}`} />
      <h1 className="text-2xl font-bold md:text-3xl">{t('editor.title')}</h1>

      <div className="mt-4 flex flex-wrap gap-2">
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

      <div className="mt-4 grid gap-4 md:grid-cols-[1fr_260px]">
        <div className="space-y-1 md:order-first">
          {tracks.isPending && <p className="text-muted-foreground">{t('common.loading')}</p>}
          {tracks.isError && (
            <ErrorState error={tracks.error} onRetry={() => void tracks.refetch()} />
          )}
          {filtered.map((track) => (
            <div
              key={track.id}
              onClick={() => setSelected(track.track_no)}
              className={
                selected === track.track_no
                  ? 'flex items-center gap-3 rounded-md border border-primary bg-primary/10 p-2'
                  : 'flex items-center gap-3 rounded-md border border-border bg-card p-2 hover:bg-accent'
              }
            >
              <img
                src={`/api/tracks/${track.id}/thumb`}
                alt=""
                loading="lazy"
                decoding="async"
                className="h-12 w-16 shrink-0 rounded bg-muted object-cover"
              />
              <span className="w-12 font-medium tabular-nums">{track.identity ?? '—'}</span>
              <span className="w-12 text-xs text-muted-foreground tabular-nums">#{track.track_no}</span>
              <span className="flex-1 text-sm text-muted-foreground tabular-nums">
                {((track.frame_to - track.frame_from) / fps).toFixed(1)} с
              </span>
              {track.hidden && <Badge variant="destructive">{t('editor.hiddenBadge')}</Badge>}
              {track.number != null ? (
                <Badge>№{track.number}</Badge>
              ) : (
                <Badge variant="muted">
                  {track.identity ? t('editor.noNumber') : t('editor.unassigned')}
                </Badge>
              )}
            </div>
          ))}
          {filter !== 'hidden' && shortCount > 0 && (
            <Button variant="ghost" size="sm" onClick={() => setShowShort((value) => !value)}>
              {showShort
                ? t('editor.hideShort')
                : t('editor.showShort', { count: shortCount })}
            </Button>
          )}
        </div>

        {/* Beside the list and sticky on tablet/desktop; above the list on phones, so the
            actions are never thousands of pixels below. */}
        <div className="order-first space-y-3 self-start rounded-md border border-border bg-card p-3 md:sticky md:top-4 md:order-last md:max-h-[calc(100vh-2rem)] md:overflow-y-auto">
          <div className="text-sm font-medium">
            {selectedTrack
              ? t('editor.selected', {
                  label: selectedTrack.identity ?? '—',
                  no: selectedTrack.track_no,
                })
              : t('editor.selectHint')}
          </div>
          <div className="space-y-2">
            <Label>{t('editor.team')}</Label>
            <Select value={teamId} onChange={(event) => setTeamId(event.target.value)}>
              <option value="">—</option>
              {teams.data?.map((team) => (
                <option key={team.id} value={team.id}>
                  {team.name}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-2">
            <Label>{t('editor.number')}</Label>
            <Input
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
            <Label>{t('editor.moveToSlot')}</Label>
            <div className="flex gap-2">
              <Input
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

          <div className="grid grid-cols-2 gap-2">
            <Button
              variant="outline"
              disabled={selected == null || edit.isPending}
              onClick={() => edit.mutate(() => tracksApi.delete(videoId!, selected!))}
            >
              {t('editor.delete')}
            </Button>
            <Button
              variant="outline"
              disabled={selected == null || edit.isPending}
              onClick={() => edit.mutate(() => tracksApi.restore(videoId!, selected!))}
            >
              {t('editor.restore')}
            </Button>
          </div>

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
                      time: (Math.abs(gap) / fps).toFixed(1),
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
                onClick={() => {
                  if (mergeTarget) {
                    edit.mutate(() =>
                      tracksApi.merge(videoId!, [selectedTrack.track_no, mergeTarget.track_no]),
                    )
                  }
                }}
              >
                {t('editor.merge')}
              </Button>
            </div>
          )}

          {selectedTrack && selectedTrack.frame_to > selectedTrack.frame_from && (
            <SplitPanel
              key={`${selectedTrack.track_no}-${selectedTrack.frame_from}-${selectedTrack.frame_to}`}
              track={selectedTrack}
              fps={fps}
              disabled={edit.isPending}
              onSplit={(frame) =>
                edit.mutate(() => tracksApi.split(videoId!, selectedTrack.track_no, frame))
              }
            />
          )}

          <Button
            variant="outline"
            className="w-full"
            disabled={!lastEdit || edit.isPending}
            onClick={() => edit.mutate(() => tracksApi.undoLast(videoId!))}
          >
            {lastEdit
              ? t('editor.undoLast', { action: t(`editor.op.${lastEdit.op}`) })
              : t('editor.undo')}
          </Button>
        </div>
      </div>
    </div>
  )
}
