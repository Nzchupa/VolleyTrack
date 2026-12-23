import { useEffect, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowUp, Download, Pencil, Play, Trash2, Upload } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { BackButton } from '@/components/BackButton'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { Select } from '@/components/ui/select'
import { Tabs } from '@/components/ui/tabs'
import { FormationTab } from '@/features/analysis/FormationTab'
import { PlayersTab } from '@/features/analysis/PlayersTab'
import { RalliesTab } from '@/features/analysis/RalliesTab'
import { CloudConfirmDialog } from '@/features/cloud/CloudConfirmDialog'
import { EventDialog } from '@/features/events/EventDialog'
import { ReadinessCard } from '@/features/events/ReadinessCard'
import { ProcessingRing } from '@/features/jobs/ProcessingRing'
import { PlayerView } from '@/features/player/PlayerView'
import { startUpload, useUpload } from '@/features/upload/uploads'
import { downloadExport, eventsApi, jobsApi, settingsApi, videosApi, type Event, type Video } from '@/lib/api'

const TABS = ['videos', 'players', 'formation', 'rallies'] as const

export default function EventPage() {
  const { eventId } = useParams<{ eventId: string }>()
  const { t } = useTranslation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  // Tab, open video and its time live in the address, so a reload or "Назад" from the
  // calibration comes back to the same place.
  // DE: Tab, offenes Video und Zeit stehen in der Adresse; Neuladen oder „Zurück“ führt
  // wieder an dieselbe Stelle.
  const [params, setParams] = useSearchParams()
  const tab = TABS.find((value) => value === params.get('tab')) ?? 'videos'
  function setTab(value: string) {
    changeParams({ tab: value })
  }
  function changeParams(changes: Record<string, string | null>) {
    setParams(
      (prev) => {
        for (const [key, value] of Object.entries(changes)) {
          if (value === null) {
            prev.delete(key)
          } else {
            prev.set(key, value)
          }
        }
        return prev
      },
      { replace: true },
    )
  }
  const openVideo = (videoId: string, time = 0) =>
    changeParams({ tab: 'videos', video: videoId, t: time.toFixed(1) })
  const [editOpen, setEditOpen] = useState(false)
  const openVideos = () => setTab('videos')

  const event = useQuery({ queryKey: ['event', eventId], queryFn: () => eventsApi.get(eventId!) })

  const remove = useMutation({
    mutationFn: () => eventsApi.remove(eventId!),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['events'] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      toast.success(t('common.deleted'))
      navigate('/')
    },
    onError: (error) => toast.error(error.message),
  })

  const tabs = TABS.map((value) => ({ value, label: t(`event.tabs.${value}`) }))

  return (
    <div>
      <BackButton fallback="/" />
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold md:text-3xl">{event.data?.title ?? '…'}</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {[event.data?.date, event.data?.location].filter(Boolean).join(' · ') || '—'}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" disabled={!event.data} onClick={() => setEditOpen(true)}>
            <Pencil size={16} />
            {t('event.edit')}
          </Button>
          <Button
            variant="outline"
            onClick={() => downloadExport(eventId!).catch((error) => toast.error(error.message))}
          >
            <Download size={16} />
            {t('event.export')}
          </Button>
          <Button
            variant="ghost"
            onClick={() => window.confirm(t('confirm.deleteEvent')) && remove.mutate()}
            disabled={remove.isPending}
          >
            <Trash2 size={16} />
            {t('common.delete')}
          </Button>
        </div>
      </div>

      {event.isError && <ErrorState error={event.error} onRetry={() => void event.refetch()} />}

      <div className="mt-4">
        <Tabs tabs={tabs} value={tab} onChange={setTab} />
      </div>

      {tab === 'videos' && (
        <VideoTab
          eventId={eventId!}
          event={event.data}
          onEditEvent={() => setEditOpen(true)}
          videoId={params.get('video')}
          startAt={Number(params.get('t')) || 0}
          onOpenVideo={openVideo}
          onSettle={(time) => changeParams({ t: time.toFixed(1) })}
        />
      )}
      {tab === 'players' && <PlayersTab eventId={eventId!} onOpenVideos={openVideos} />}
      {tab === 'formation' && <FormationTab eventId={eventId!} onOpenVideos={openVideos} />}
      {tab === 'rallies' && (
        <RalliesTab eventId={eventId!} onOpenVideos={openVideos} onWatch={openVideo} />
      )}

      <EventDialog
        open={editOpen}
        event={event.data ?? null}
        onClose={() => setEditOpen(false)}
      />
    </div>
  )
}

const STATUS_VARIANT: Record<string, 'default' | 'secondary' | 'muted' | 'destructive'> = {
  imported: 'muted',
  proxy_ready: 'secondary',
  calibrated: 'secondary',
  processing: 'default',
  processed: 'default',
  failed: 'destructive',
}

const DERIVED_QUERIES = [
  'videos',
  'video',
  'overlay',
  'positions',
  'tracks',
  'lineups',
  'rallies',
  'score',
  'heatmap',
  'event-stats',
]

interface VideoTabProps {
  eventId: string
  event: Event | undefined
  onEditEvent: () => void
  /** The video open in the player, and where to start it. */
  videoId: string | null
  startAt: number
  onOpenVideo: (videoId: string) => void
  onSettle: (time: number) => void
}

function VideoTab({
  eventId,
  event,
  onEditEvent,
  videoId,
  startAt,
  onOpenVideo,
  onSettle,
}: VideoTabProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const uploading = useUpload(eventId)
  const [preset, setPreset] = useState('balanced')
  // A cloud run costs money: it starts only after the estimate dialog (D39).
  // DE: Ein Cloud-Lauf kostet Geld: er startet erst nach dem Schätzungsdialog.
  const [cloudAsk, setCloudAsk] = useState<{ id: string; action: 'process' | 'ball' } | null>(
    null,
  )

  // Poll jobs while something runs so the progress rings and statuses stay live.
  // DE: Jobs abfragen, solange etwas läuft, damit Fortschrittsringe und Status aktuell bleiben.
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: () => jobsApi.list(),
    refetchInterval: (query) =>
      query.state.data?.some((job) => job.status === 'queued' || job.status === 'running')
        ? 2000
        : false,
  })
  const anyActive = jobs.data?.some((job) => job.status === 'queued' || job.status === 'running')
  const videos = useQuery({
    queryKey: ['videos', eventId],
    queryFn: () => videosApi.list(eventId),
    refetchInterval: anyActive ? 4000 : false,
  })
  const settings = useQuery({ queryKey: ['settings'], queryFn: settingsApi.get })
  // When the last job ends, everything derived from it is out of date.
  // DE: Endet der letzte Job, ist alles daraus Abgeleitete veraltet.
  const wasActive = useRef(false)
  useEffect(() => {
    if (wasActive.current && anyActive === false) {
      for (const key of DERIVED_QUERIES) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
    }
    if (anyActive !== undefined) {
      wasActive.current = anyActive
    }
  }, [anyActive, queryClient])
  const jobsFor = (videoId: string) => (jobs.data ?? []).filter((job) => job.video_id === videoId)

  const isProcessing = (videoId: string) =>
    process.isPending ||
    findBall.isPending ||
    jobsFor(videoId).some(
      (job) =>
        ['detect', 'ball', 'track'].includes(job.kind) &&
        (job.status === 'queued' || job.status === 'running'),
    )

  useEffect(() => {
    const value = (settings.data?.default_preset as { value?: string } | undefined)?.value
    if (value) {
      setPreset(value)
    }
  }, [settings.data])

  const upload = useMutation({
    mutationFn: (file: File) => startUpload(eventId, file),
    onSuccess: (video) => {
      if (!video) {
        toast.info(t('event.uploadCancelled'))
        return
      }
      queryClient.invalidateQueries({ queryKey: ['videos', eventId] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      toast.success(t('common.saved'))
    },
    onError: (error) => toast.error(error.message),
  })

  const remove = useMutation({
    mutationFn: (id: string) => videosApi.remove(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['videos', eventId] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      queryClient.invalidateQueries({ queryKey: ['event-stats', eventId] })
      toast.success(t('common.deleted'))
    },
    onError: (error) => toast.error(error.message),
  })

  const deleteMedia = useMutation({
    mutationFn: (id: string) => videosApi.deleteMedia(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['videos', eventId] })
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      toast.success(t('event.mediaDeleted'))
    },
    onError: (error) => toast.error(error.message),
  })

  const process = useMutation({
    mutationFn: ({ id, preset: selected }: { id: string; preset: string }) =>
      videosApi.process(id, selected),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      toast.success(t('event.processQueued'))
    },
    onError: (error) => toast.error(error.message),
  })

  const findBall = useMutation({
    mutationFn: ({ id, preset: selected }: { id: string; preset: string }) =>
      videosApi.findBall(id, selected),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['jobs'] })
      toast.success(t('event.processQueued'))
    },
    onError: (error) => toast.error(error.message),
  })

  function start(id: string, action: 'process' | 'ball') {
    if (preset === 'cloud') {
      setCloudAsk({ id, action })
    } else if (action === 'process') {
      process.mutate({ id, preset })
    } else {
      findBall.mutate({ id, preset })
    }
  }

  const reorder = useMutation({
    mutationFn: (changes: { id: string; position: number }[]) =>
      Promise.all(changes.map(({ id, position }) => videosApi.update(id, position))),
    onError: (error) => toast.error(error.message),
    // The order decides the score and the rally list too.
    // DE: Die Reihenfolge bestimmt auch Spielstand und Ballwechselliste.
    onSettled: () => {
      for (const key of ['videos', 'score', 'event-stats']) {
        void queryClient.invalidateQueries({ queryKey: [key, eventId] })
      }
    },
  })

  function move(video: Video, direction: -1 | 1) {
    const list = videos.data ?? []
    const index = list.findIndex((item) => item.id === video.id)
    const other = list[index + direction]
    if (!other) {
      return
    }
    // Number the whole list: videos uploaded by older versions all had the index 0.
    // DE: Ganze Liste nummerieren: Videos älterer Versionen hatten alle den Index 0.
    const order = [...list]
    order[index] = other
    order[index + direction] = video
    reorder.mutate(
      order
        .map((item, position) => ({ item, position }))
        .filter(({ item, position }) => item.order_index !== position)
        .map(({ item, position }) => ({ id: item.id, position })),
    )
  }

  return (
    <div className="mt-4 space-y-4">
      {/* Without videos the empty state below already names the first step.
          DE: Ohne Videos nennt schon der Leerzustand unten den ersten Schritt. */}
      {event && videos.data && videos.data.length > 0 && (
        <ReadinessCard
          event={event}
          videos={videos.data}
          processing={videos.data.some((video) => isProcessing(video.id))}
          onUpload={() => fileRef.current?.click()}
          onEditEvent={onEditEvent}
          onProcess={(id) => start(id, 'process')}
          onPlay={onOpenVideo}
        />
      )}
      <div className="flex items-center gap-2">
        <Button disabled={uploading !== undefined} onClick={() => fileRef.current?.click()}>
          <Upload size={16} />
          {t('event.upload')}
        </Button>
        <input
          ref={fileRef}
          type="file"
          accept="video/*"
          className="hidden"
          onChange={(event) => {
            const file = event.target.files?.[0]
            if (file) {
              upload.mutate(file)
            }
            event.target.value = ''
          }}
        />
        <Select className="w-40 min-w-0" value={preset} onChange={(event) => setPreset(event.target.value)}>
          <option value="fast">{t('preset.fast')}</option>
          <option value="balanced">{t('preset.balanced')}</option>
          <option value="accurate">{t('preset.accurate')}</option>
          <option value="eco">{t('preset.eco')}</option>
          <option value="cloud">{t('preset.cloud')}</option>
        </Select>
      </div>
      {preset === 'eco' && (
        <p className="max-w-2xl text-sm text-muted-foreground">{t('event.ecoHint')}</p>
      )}

      <CloudConfirmDialog
        videoId={cloudAsk?.id ?? null}
        onClose={() => setCloudAsk(null)}
        onConfirm={(id) => {
          if (cloudAsk?.action === 'ball') {
            findBall.mutate({ id, preset: 'cloud' })
          } else {
            process.mutate({ id, preset: 'cloud' })
          }
          setCloudAsk(null)
        }}
      />

      {uploading && (
        <div className="space-y-2 rounded-lg border border-border bg-card p-3">
          <div className="flex items-center gap-3 text-sm">
            <span className="min-w-0 flex-1 truncate">{uploading.name}</span>
            <span className="text-muted-foreground">
              {uploading.progress < 100
                ? `${Math.floor(uploading.progress)} %`
                : t('event.uploadStoring')}
            </span>
            <Button size="sm" variant="outline" onClick={uploading.cancel}>
              {t('common.cancel')}
            </Button>
          </div>
          <Progress value={uploading.progress} />
          <p className="text-xs text-muted-foreground">{t('event.uploadHint')}</p>
        </div>
      )}

      {videos.data && videos.data.length > 0 ? (
        <div className="space-y-2">
          {[...videos.data]
            .sort((a, b) => a.order_index - b.order_index)
            .map((video, index, list) => (
              <div
                key={video.id}
                className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card p-3"
              >
                <div className="flex flex-col">
                  <button
                    type="button"
                    disabled={index === 0 || reorder.isPending}
                    onClick={() => move(video, -1)}
                    className="rounded p-0.5 hover:bg-accent disabled:opacity-30"
                    aria-label={t('event.moveUp')}
                  >
                    <ArrowUp size={14} />
                  </button>
                  <button
                    type="button"
                    disabled={index === list.length - 1 || reorder.isPending}
                    onClick={() => move(video, 1)}
                    className="rounded p-0.5 hover:bg-accent disabled:opacity-30"
                    aria-label={t('event.moveDown')}
                  >
                    <ArrowDown size={14} />
                  </button>
                </div>
                <div className="min-w-0 flex-1 basis-32">
                  <div className="truncate text-sm font-medium">{video.original_filename}</div>
                  <div className="text-xs text-muted-foreground">
                    {video.width}×{video.height}
                    {video.duration_s ? ` · ${video.duration_s.toFixed(1)} s` : ''}
                  </div>
                </div>
                {jobsFor(video.id).length > 0 && <ProcessingRing jobs={jobsFor(video.id)} />}
                <Badge variant={STATUS_VARIANT[video.status] ?? 'muted'}>
                  {t(`event.videoStatus.${video.status}`, { defaultValue: video.status })}
                </Badge>
                <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
                <button
                  type="button"
                  onClick={() => onOpenVideo(video.id)}
                  className="rounded-md p-1 hover:bg-accent"
                  aria-label={t('event.play')}
                >
                  <Play size={16} />
                </button>
                <Link
                  to={`/events/${eventId}/videos/${video.id}/calibrate`}
                  className="inline-flex h-9 items-center rounded-md bg-secondary px-3 text-sm hover:bg-secondary/80"
                >
                  {t('event.calibrate')}
                </Link>
                <Link
                  to={`/events/${eventId}/videos/${video.id}/editor`}
                  className="inline-flex h-9 items-center rounded-md bg-secondary px-3 text-sm hover:bg-secondary/80"
                >
                  {t('event.editor')}
                </Link>
                <Button
                  size="sm"
                  variant="secondary"
                  disabled={
                    video.status === 'imported' ||
                    video.status === 'proxy_ready' ||
                    isProcessing(video.id)
                  }
                  title={isProcessing(video.id) ? t('event.processing') : undefined}
                  onClick={() => start(video.id, 'process')}
                >
                  {t('event.process')}
                </Button>
                {video.status === 'processed' && !video.media_deleted && (
                  <Button
                    size="sm"
                    variant="outline"
                    title={t('event.findBallHint')}
                    disabled={isProcessing(video.id)}
                    onClick={() => start(video.id, 'ball')}
                  >
                    {t('event.findBall')}
                  </Button>
                )}
                {!video.media_deleted && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => {
                      if (window.confirm(t('event.confirmDeleteMedia'))) {
                        deleteMedia.mutate(video.id)
                      }
                    }}
                  >
                    {t('event.deleteMedia')}
                  </Button>
                )}
                <button
                  type="button"
                  onClick={() => window.confirm(t('confirm.deleteVideo')) && remove.mutate(video.id)}
                  className="rounded-md p-1 hover:bg-accent"
                  aria-label={t('common.delete')}
                >
                  <Trash2 size={16} />
                </button>
                </div>
              </div>
            ))}
        </div>
      ) : videos.isPending ? (
        <p className="text-muted-foreground">{t('common.loading')}</p>
      ) : videos.isError ? (
        <ErrorState error={videos.error} onRetry={() => void videos.refetch()} />
      ) : (
        <EmptyState text={t('event.noVideos')}>
          <Button disabled={uploading !== undefined} onClick={() => fileRef.current?.click()}>
            <Upload size={16} />
            {t('event.upload')}
          </Button>
        </EmptyState>
      )}

      {videoId && videos.data?.some((video) => video.id === videoId) && (
        // A new player per video: time, picked player and drafts belong to one video.
        // DE: Neuer Player je Video: Zeit, Auswahl und Entwürfe gehören zu einem Video.
        <PlayerView key={videoId} videoId={videoId} startAt={startAt} onSettle={onSettle} />
      )}
    </div>
  )
}
