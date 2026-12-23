import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Film, Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Chips } from '@/components/ui/chips'
import { Select } from '@/components/ui/select'
import { useEventTeams } from '@/features/analysis/useEventTeams'
import { ExportRow } from '@/features/player/ExportRow'
import {
  jobsApi,
  notesApi,
  reelsApi,
  scoreApi,
  UNSURE,
  videosApi,
  type ExportOverlay,
  type ExportResolution,
} from '@/lib/api'
import { formatClock, formatDateTime } from '@/lib/format'
import { cn } from '@/lib/utils'

import { BestControls, PlayerControls } from './AutoControls'
import { REEL_MODES, type ReelMode } from './mode'
import {
  actionRows,
  bestRallies,
  firstPlayer,
  inGroup,
  isOfPlayer,
  reelLength,
  reelRows,
  type ActionGroup,
  type ReelRow,
} from './reelRows'

const OVERLAYS: ExportOverlay[] = ['none', 'boxes', 'skeletons', 'both']
const RESOLUTIONS: ExportResolution[] = ['source', '720', '480']

interface ReelTabProps {
  eventId: string
  mode: ReelMode
  onModeChange: (mode: ReelMode) => void
  /** Whose actions are cut, as in reelRows.ts; null: the first player there is. */
  playerKey: string | null
  onPlayerChange: (key: string) => void
  onOpenVideos: () => void
  /** Opens a video in the player at a time in seconds. */
  onWatch: (videoId: string, time: number) => void
}

/** The best rallies, the actions of a player or anything picked by hand as one video. */
export function ReelTab({
  eventId,
  mode,
  onModeChange,
  playerKey,
  onPlayerChange,
  onOpenVideos,
  onWatch,
}: ReelTabProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  // What the program picked is taken unless the owner dropped it.
  // DE: Was das Programm wählte, gilt, solange der Besitzer es nicht abwählt.
  const [dropped, setDropped] = useState<ReadonlySet<string>>(new Set())
  const [count, setCount] = useState(10)
  const [pointsOf, setPointsOf] = useState('')
  const [group, setGroup] = useState<ActionGroup>('attacks')
  const [onlyWon, setOnlyWon] = useState(false)
  const [captions, setCaptions] = useState(true)
  const [overlay, setOverlay] = useState<ExportOverlay>('none')
  const [labels, setLabels] = useState(false)
  const [minimap, setMinimap] = useState(false)
  const [ball, setBall] = useState(false)
  const [resolution, setResolution] = useState<ExportResolution>('720')

  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const notes = useQuery({ queryKey: ['notes', eventId], queryFn: () => notesApi.event(eventId) })
  const videos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId) })
  const teams = useEventTeams(eventId)
  const highlights = useQuery({
    queryKey: ['highlights', eventId],
    queryFn: () => reelsApi.highlights(eventId),
  })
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
  const actions = highlights.data?.actions ?? []
  const whose =
    playerKey && actions.some((action) => isOfPlayer(action, playerKey))
      ? playerKey
      : firstPlayer(actions, teams.map((team) => team.id))
  const shown =
    mode === 'manual'
      ? rows
      : mode === 'best'
        ? bestRallies(rows, highlights.data?.rallies ?? [], count, pointsOf)
        : actionRows(
            videos.data ?? [],
            score.data?.rallies ?? [],
            actions.filter(
              (action) =>
                isOfPlayer(action, whose) &&
                inGroup(action.kind, group) &&
                (!onlyWon || action.won),
            ),
          )
  const isChosen = (row: ReelRow) =>
    !row.noMedia && (mode === 'manual' ? picked.has(row.id) : !dropped.has(row.id))
  const usable = shown.filter((row) => !row.noMedia)
  const chosen = usable.filter(isChosen)
  const create = useMutation({
    mutationFn: () =>
      reelsApi.create(eventId, {
        rally_ids: chosen.filter((row) => row.kind === 'rally').map((row) => row.id),
        note_ids: chosen.filter((row) => row.kind === 'note').map((row) => row.id),
        action_ids: chosen.filter((row) => row.kind === 'action').map((row) => row.id),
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

  const failed = [score, notes, videos, highlights].find((query) => query.isError && !query.data)
  if (failed?.error) {
    return <ErrorState error={failed.error} onRetry={() => void failed.refetch()} />
  }
  if (score.isPending || notes.isPending || videos.isPending || highlights.isPending) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }
  if (rows.length === 0 && actions.length === 0) {
    return (
      <EmptyState text={t('reel.empty')}>
        <Button onClick={onOpenVideos}>{t('event.toVideos')}</Button>
      </EmptyState>
    )
  }

  function pick(found: ReelRow[]) {
    const ids = new Set(found.map((row) => row.id))
    if (mode === 'manual') {
      setPicked(ids)
    } else {
      setDropped(new Set(usable.filter((row) => !ids.has(row.id)).map((row) => row.id)))
    }
  }
  const toggle = (row: ReelRow) =>
    pick(chosen.includes(row) ? chosen.filter((other) => other !== row) : [...chosen, row])
  const teamName = (id: string | null) => teams.find((team) => team.id === id)?.name
  function rowName(row: ReelRow): string {
    if (row.action) {
      const { kind, number, team_id } = row.action
      return t('reel.actionOf', {
        action: t(`actions.kind.${kind}`),
        who: number != null ? `№${number}` : (teamName(team_id) ?? ''),
        time: formatClock(row.time),
      })
    }
    return row.kind === 'rally'
      ? t('reel.rally', { no: row.no })
      : t('reel.moment', { time: formatClock(row.time) })
  }
  function rowFacts(row: ReelRow): string {
    const { rally, action } = row
    return [
      row.kind === 'rally' && formatClock(row.time),
      action && row.no && t('reel.rally', { no: row.no }),
      rally?.set_no && t('formation.set', { no: rally.set_no }),
      rally?.points_after && `${rally.points_after[0]}:${rally.points_after[1]}`,
      !action && rally && teamName(rally.point_team_id),
      action?.won && t('reel.won'),
      action?.source === 'auto' &&
        t((action.confidence ?? 1) < UNSURE ? 'actions.autoUnsure' : 'actions.auto'),
      row.noMedia && t('reel.noMedia'),
    ]
      .filter(Boolean)
      .join(' · ')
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
        <Chips
          label={t('reel.mode')}
          items={REEL_MODES.map((value) => ({ value, label: t(`reel.modes.${value}`) }))}
          value={mode}
          onChange={(value) => onModeChange(value as ReelMode)}
        />
        {mode === 'best' && (
          <BestControls
            count={count}
            onCountChange={setCount}
            teams={teams.filter((team) =>
              [score.data?.team_a_id, score.data?.team_b_id].includes(team.id),
            )}
            pointsOf={pointsOf}
            onPointsOfChange={setPointsOf}
          />
        )}
        {mode === 'player' && actions.length > 0 && (
          <PlayerControls
            actions={actions}
            teams={teams}
            playerKey={whose}
            onPlayerChange={onPlayerChange}
            group={group}
            onGroupChange={setGroup}
            onlyWon={onlyWon}
            onOnlyWonChange={setOnlyWon}
          />
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            variant="outline"
            disabled={usable.length === 0}
            onClick={() => pick(usable)}
          >
            {t('reel.all')}
          </Button>
          {mode === 'manual' && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => pick(usable.filter((row) => row.notes.length > 0))}
            >
              {t('reel.withNotes')}
            </Button>
          )}
          <Button size="sm" variant="ghost" disabled={chosen.length === 0} onClick={() => pick([])}>
            {t('reel.none')}
          </Button>
        </div>
        {shown.length === 0 && (
          <p className="text-sm text-muted-foreground">
            {t(
              mode === 'best'
                ? 'reel.noneBest'
                : actions.length === 0
                  ? 'reel.noActions'
                  : 'reel.noneOfPlayer',
            )}
          </p>
        )}
        <ul
          className={cn(
            'divide-y divide-border rounded-lg border border-border',
            shown.length === 0 && 'hidden',
          )}
        >
          {shown.map((row) => {
            const name = rowName(row)
            return (
              <li key={row.id} className="flex items-start gap-2 p-2 text-sm">
                <label className="flex min-h-11 min-w-0 flex-1 cursor-pointer items-start gap-3 py-1 lg:min-h-8">
                  <input
                    type="checkbox"
                    className="mt-1"
                    aria-label={name}
                    disabled={row.noMedia}
                    checked={isChosen(row)}
                    onChange={() => toggle(row)}
                  />
                  <span className="min-w-0">
                    <span className="font-medium">{name}</span>{' '}
                    <span className="text-muted-foreground tabular-nums">{rowFacts(row)}</span>
                    {row.reasons && row.reasons.length > 0 && (
                      <span className="block text-xs text-muted-foreground">
                        {row.reasons.map((reason) => t(`reel.reason.${reason}`)).join(', ')}
                      </span>
                    )}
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
                  onClick={() => onWatch(row.videoId, row.action ? row.from : row.time)}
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
                  time: formatClock(reelLength(chosen)),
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
