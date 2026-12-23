import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Film, Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { ExportRow } from '@/features/player/ExportRow'
import {
  jobsApi,
  notesApi,
  reelsApi,
  scoreApi,
  teamsApi,
  videosApi,
  type ExportOverlay,
  type ExportResolution,
} from '@/lib/api'
import { durationText, formatClock, formatDateTime } from '@/lib/format'

import { reelRows, type ReelRow } from './reelRows'

const OVERLAYS: ExportOverlay[] = ['none', 'boxes', 'skeletons', 'both']
const RESOLUTIONS: ExportResolution[] = ['source', '720', '480']

interface ReelTabProps {
  eventId: string
  onOpenVideos: () => void
  /** Opens a video in the player at a time in seconds. */
  onWatch: (videoId: string, time: number) => void
}

/** Pick rallies and moments and save them as one video for the team. */
export function ReelTab({ eventId, onOpenVideos, onWatch }: ReelTabProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const [captions, setCaptions] = useState(true)
  const [overlay, setOverlay] = useState<ExportOverlay>('none')
  const [labels, setLabels] = useState(false)
  const [minimap, setMinimap] = useState(false)
  const [ball, setBall] = useState(false)
  const [resolution, setResolution] = useState<ExportResolution>('720')

  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const notes = useQuery({ queryKey: ['notes', eventId], queryFn: () => notesApi.event(eventId) })
  const videos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const reels = useQuery({
    queryKey: ['reels', eventId],
    queryFn: () => reelsApi.list(eventId),
    // Poll only while one is waiting or rendering (DE: nur abfragen, solange einer rendert).
    refetchInterval: (query) =>
      query.state.data?.some((reel) => reel.status === 'queued' || reel.status === 'running')
        ? 1500
        : false,
  })

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['reels', eventId] })
    void queryClient.invalidateQueries({ queryKey: ['jobs'] })
  }
  const onError = (error: Error) => toast.error(error.message)
  const cancel = useMutation({ mutationFn: jobsApi.cancel, onSuccess: refresh, onError })
  const remove = useMutation({ mutationFn: jobsApi.remove, onSuccess: refresh, onError })

  const rows = reelRows(videos.data ?? [], score.data?.rallies ?? [], notes.data ?? [])
  const usable = rows.filter((row) => !row.noMedia)
  const chosen = usable.filter((row) => picked.has(row.id))
  const create = useMutation({
    mutationFn: () =>
      reelsApi.create(eventId, {
        rally_ids: chosen.filter((row) => row.kind === 'rally').map((row) => row.id),
        note_ids: chosen.filter((row) => row.kind === 'note').map((row) => row.id),
        captions,
        overlay,
        labels,
        minimap,
        ball,
        resolution,
      }),
    onSuccess: () => {
      toast.success(t('reel.queued'))
      refresh()
    },
    onError,
  })

  const failed = [score, notes, videos].find((query) => query.isError && !query.data)
  if (failed?.error) {
    return <ErrorState error={failed.error} onRetry={() => void failed.refetch()} />
  }
  if (score.isPending || notes.isPending || videos.isPending) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (rows.length === 0) {
    return (
      <EmptyState text={t('reel.empty')}>
        <Button onClick={onOpenVideos}>{t('event.toVideos')}</Button>
      </EmptyState>
    )
  }

  const pick = (found: ReelRow[]) => setPicked(new Set(found.map((row) => row.id)))
  const teamName = (id: string | null) => teams.data?.find((team) => team.id === id)?.name
  function toggle(id: string) {
    const next = new Set(picked)
    if (!next.delete(id)) {
      next.add(id)
    }
    setPicked(next)
  }
  const checks = [
    ['reel.captions', captions, setCaptions],
    ['reel.labels', labels, setLabels],
    ['export.minimap', minimap, setMinimap],
    ['export.ball', ball, setBall],
  ] as const

  return (
    <div className="mt-4 grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_300px]">
      <div className="min-w-0 space-y-3">
        <p className="text-sm text-muted-foreground">{t('reel.intro')}</p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => pick(usable)}>
            {t('reel.all')}
          </Button>
          <Button
            size="sm"
            variant="outline"
            onClick={() => pick(usable.filter((row) => row.notes.length > 0))}
          >
            {t('reel.withNotes')}
          </Button>
          <Button size="sm" variant="ghost" disabled={picked.size === 0} onClick={() => pick([])}>
            {t('reel.none')}
          </Button>
        </div>
        <ul className="divide-y divide-border rounded-lg border border-border">
          {rows.map((row) => {
            const rally = row.rally
            const name =
              row.kind === 'rally'
                ? t('reel.rally', { no: row.no })
                : t('reel.moment', { time: formatClock(row.time) })
            const facts = [
              row.kind === 'rally' && formatClock(row.time),
              rally?.set_no && t('formation.set', { no: rally.set_no }),
              rally?.points_after && `${rally.points_after[0]}:${rally.points_after[1]}`,
              rally && teamName(rally.point_team_id),
              row.noMedia && t('reel.noMedia'),
            ].filter(Boolean)
            return (
              <li key={row.id} className="flex items-start gap-2 p-2 text-sm">
                <label className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-start gap-3 py-1 lg:min-h-8">
                  <input
                    type="checkbox"
                    className="mt-1"
                    aria-label={name}
                    disabled={row.noMedia}
                    checked={!row.noMedia && picked.has(row.id)}
                    onChange={() => toggle(row.id)}
                  />
                  <span className="min-w-0">
                    <span className="font-medium">{name}</span>{' '}
                    <span className="text-muted-foreground tabular-nums">{facts.join(' · ')}</span>
                    {row.notes.map((text, index) => (
                      <span key={index} className="block whitespace-pre-line break-words">
                        {text}
                      </span>
                    ))}
                  </span>
                </label>
                <Button
                  size="sm"
                  variant="ghost"
                  disabled={row.noMedia}
                  aria-label={`${t('reel.watch')}: ${name}`}
                  onClick={() => onWatch(row.videoId, row.time)}
                >
                  <Play size={14} aria-hidden />
                </Button>
              </li>
            )
          })}
        </ul>
      </div>

      <div className="space-y-4 lg:sticky lg:top-4">
        <section
          className="space-y-3 rounded-lg border border-border bg-card p-3 text-sm"
          aria-label={t('reel.options')}
        >
          {checks.map(([key, value, set]) => (
            <label key={key} className="flex items-center gap-2">
              <input type="checkbox" checked={value} onChange={(e) => set(e.target.checked)} />
              {t(key)}
            </label>
          ))}
          <label className="block space-y-1">
            <span>{t('export.overlay')}</span>
            <Select
              value={overlay}
              onChange={(event) => setOverlay(event.target.value as ExportOverlay)}
            >
              {OVERLAYS.map((value) => (
                <option key={value} value={value}>
                  {t(`export.overlays.${value}`)}
                </option>
              ))}
            </Select>
          </label>
          <label className="block space-y-1">
            <span>{t('export.resolution')}</span>
            <Select
              value={resolution}
              onChange={(event) => setResolution(event.target.value as ExportResolution)}
            >
              {RESOLUTIONS.map((value) => (
                <option key={value} value={value}>
                  {t(`export.resolutions.${value}`)}
                </option>
              ))}
            </Select>
          </label>
          <p aria-live="polite">
            {chosen.length === 0
              ? t('reel.nothing')
              : t('reel.selected', {
                  count: chosen.length,
                  time: durationText(
                    t,
                    chosen.reduce((sum, row) => sum + row.length, 0),
                  ),
                })}
          </p>
          <Button
            className="w-full"
            disabled={chosen.length === 0 || create.isPending}
            onClick={() => create.mutate()}
          >
            <Film size={16} aria-hidden />
            {t('reel.create')}
          </Button>
        </section>

        {(reels.data ?? []).length > 0 && (
          <section className="space-y-2">
            <h2 className="text-sm font-semibold">{t('reel.list')}</h2>
            <ul className="space-y-2" aria-label={t('reel.list')}>
              {reels.data?.map((reel) => (
                <ExportRow
                  key={reel.id}
                  item={reel}
                  title={t('reel.item', {
                    time: formatDateTime(reel.created_at),
                    count: reel.clips,
                    length: formatClock(reel.duration_s),
                  })}
                  onCancel={() => cancel.mutate(reel.id)}
                  onRemove={() => remove.mutate(reel.id)}
                />
              ))}
            </ul>
          </section>
        )}
      </div>
    </div>
  )
}
