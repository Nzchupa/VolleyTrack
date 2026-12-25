import { useEffect, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChartColumn, Cpu, Download, EllipsisVertical, Pencil, Trash2, Upload } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { toast } from 'sonner'

import { BackButton } from '@/components/BackButton'
import { confirmAction } from '@/components/confirm'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Menu } from '@/components/ui/menu'
import { Progress } from '@/components/ui/progress'
import { Select } from '@/components/ui/select'
import { Tabs } from '@/components/ui/tabs'
import { ActionsTab } from '@/features/actions/ActionsTab'
import { FormationTab } from '@/features/analysis/FormationTab'
import { OverviewTab } from '@/features/analysis/OverviewTab'
import { PlayersTab } from '@/features/analysis/PlayersTab'
import { RalliesTab } from '@/features/analysis/RalliesTab'
import { CloudConfirmDialog } from '@/features/cloud/CloudConfirmDialog'
import { EventDialog } from '@/features/events/EventDialog'
import { ReadinessCard } from '@/features/events/ReadinessCard'
import { VideoRow } from '@/features/events/VideoRow'
import { ProcessDialog } from '@/features/process/ProcessDialog'
import { PlayerView } from '@/features/player/PlayerView'
import { REEL_MODES } from '@/features/reels/mode'
import { ReelTab } from '@/features/reels/ReelTab'
import { ReviewPanel } from '@/features/review/ReviewPanel'
import { ScoreCheckPanel } from '@/features/score/ScoreCheckPanel'
import { useUploads } from '@/features/upload/uploads'
import { useUploadVideos } from '@/features/upload/useUploadVideos'
import { downloadExport, eventsApi, jobsApi, settingsApi, teamsApi, videosApi, type Event, type Team, type Video } from '@/lib/api'
import { formatDate } from '@/lib/format'
import { cn } from '@/lib/utils'

const TABS = ['videos', 'overview', 'players', 'actions', 'formation', 'rallies', 'reel'] as const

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
    changeParams({ tab: value, review: null, check: null })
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
    changeParams({ tab: 'videos', video: videoId, t: time.toFixed(1), check: null })
  const showPlayer = (player: string) => changeParams({ tab: 'players', player, people: null })
  const [editOpen, setEditOpen] = useState(false)
  const openVideos = () => setTab('videos')

  const event = useQuery({ queryKey: ['event', eventId], queryFn: () => eventsApi.get(eventId!) })

  const videos = useQuery({
    queryKey: ['videos', eventId],
    queryFn: () => videosApi.list(eventId!),
  })
  const anyProcessed = videos.data?.some((video) => video.status === 'processed')

  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const teamNames = [event.data?.team_a_id, event.data?.team_b_id]
    .map((id) => teams.data?.find((team) => team.id === id)?.name)
    .filter(Boolean)
    .join(' — ')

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

  const save = useMutation({
    mutationFn: (format: 'pdf' | 'xlsx') => downloadExport(event.data!, format),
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
            {[teamNames, event.data?.date && formatDate(event.data.date), event.data?.location].filter(Boolean).join(' · ') || '—'}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Menu
            label={t('event.export.menu')}
            trigger={
              <>
                <Download size={16} aria-hidden />
                {t('event.export.menu')}
              </>
            }
            triggerProps={{ variant: 'outline', size: 'default' }}
            align="left"
            items={(['pdf', 'xlsx'] as const).map((format) => ({
              key: format,
              label: t(`event.export.${format}`),
              disabled: !event.data || !anyProcessed || save.isPending,
              hint: anyProcessed ? undefined : t('event.export.notYet'),
              onSelect: () => save.mutate(format),
            }))}
          />
          <Menu
            label={t('event.more')}
            trigger={<EllipsisVertical size={18} aria-hidden />}
            items={[
              {
                key: 'edit',
                label: t('event.edit'),
                icon: <Pencil size={16} aria-hidden />,
                disabled: !event.data,
                onSelect: () => setEditOpen(true),
              },
              {
                key: 'delete',
                label: t('event.delete'),
                icon: <Trash2 size={16} aria-hidden />,
                destructive: true,
                disabled: remove.isPending,
                onSelect: async () => {
                  if (await confirmAction(t('confirm.deleteEvent'), t('common.delete'))) {
                    remove.mutate()
                  }
                },
              },
            ]}
          />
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
          teams={teams.data ?? []}
          onEditEvent={() => setEditOpen(true)}
          videoId={params.get('video')}
          startAt={Number(params.get('t')) || 0}
          onOpenVideo={openVideo}
          onOpenStats={() => setTab('overview')}
          onSettle={(time) => changeParams({ t: time.toFixed(1) })}
        />
      )}
      {tab === 'overview' && (
        <OverviewTab
          eventId={eventId!}
          part={params.get('part') ?? ''}
          onPartChange={(part) => changeParams({ part: part || null })}
          onOpenVideos={openVideos}
          onOpenRallies={() => setTab('rallies')}
          onWatch={openVideo}
          onShowPlayer={showPlayer}
        />
      )}
      {tab === 'players' && (
        <PlayersTab
          eventId={eventId!}
          part={params.get('part') ?? ''}
          onPartChange={(part) => changeParams({ part: part || null })}
          view={params.get('people') ?? ''}
          onViewChange={(people) => changeParams({ people: people || null })}
          playerKey={params.get('player')}
          onPlayerChange={(player) => changeParams({ player })}
          onOpenVideos={openVideos}
          onOpenRallies={() => setTab('rallies')}
          onWatch={openVideo}
        />
      )}
      {tab === 'actions' && (
        <ActionsTab
          eventId={eventId!}
          view={params.get('view') ?? ''}
          onViewChange={(view) => changeParams({ view: view || null })}
          onWatch={openVideo}
          part={params.get('part') ?? ''}
          onPartChange={(part) => changeParams({ part: part || null })}
          onOpenVideos={openVideos}
          onShowPlayer={showPlayer}
        />
      )}
      {tab === 'formation' && (
        <FormationTab eventId={eventId!} onOpenVideos={openVideos} onWatch={openVideo} />
      )}
      {tab === 'rallies' && params.has('review') && (
        <ReviewPanel eventId={eventId!} onClose={() => changeParams({ review: null })} />
      )}
      {tab === 'rallies' && !params.has('review') && params.has('check') && (
        <ScoreCheckPanel
          eventId={eventId!}
          onClose={() => changeParams({ check: null })}
          onWatch={openVideo}
        />
      )}
      {tab === 'rallies' && !params.has('review') && !params.has('check') && (
        <RalliesTab
          eventId={eventId!}
          onOpenVideos={openVideos}
          onWatch={openVideo}
          part={params.get('part') ?? ''}
          onPartChange={(part) => changeParams({ part: part || null })}
          onReview={() => changeParams({ review: '1' })}
          onCheckScore={() => changeParams({ check: '1' })}
          onShowPlayers={(rallyId) =>
            changeParams({ tab: 'players', part: `rally:${rallyId}`, people: null })
          }
        />
      )}

      {tab === 'reel' && (
        <ReelTab
          eventId={eventId!}
          mode={REEL_MODES.find((value) => value === params.get('cut')) ?? 'best'}
          onModeChange={(cut) => changeParams({ cut })}
          playerKey={params.get('player')}
          onPlayerChange={(player) => changeParams({ player })}
          onOpenVideos={openVideos}
          onWatch={openVideo}
        />
      )}

      <EventDialog
        open={editOpen}
        event={event.data ?? null}
        onClose={() => setEditOpen(false)}
      />
    </div>
  )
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
  'notes',
  'actions',
  'event-actions',
  'event-shots',
  'event-defence',
  'scout',
  'highlights',
  'review',
  'score-check',
]

interface VideoTabProps {
  eventId: string
  event: Event | undefined
  teams: Team[]
  onEditEvent: () => void
  /** The video open in the player, and where to start it. */
  videoId: string | null
  startAt: number
  onOpenVideo: (videoId: string) => void
  onOpenStats: () => void
  onSettle: (time: number) => void
}

function VideoTab({
  eventId,
  event,
  teams,
  onEditEvent,
  videoId,
  startAt,
  onOpenVideo,
  onOpenStats,
  onSettle,
}: VideoTabProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const uploads = useUploads(eventId)
  const uploadVideos = useUploadVideos()
  const [dropping, setDropping] = useState(false)
  const [preset, setPreset] = useState('balanced')
  // A cloud run costs money: it starts only after the estimate dialog (D39).
  // DE: Ein Cloud-Lauf kostet Geld: er startet erst nach dem Schätzungsdialog.
  const [cloudAsk, setCloudAsk] = useState<{ id: string; action: 'process' | 'ball' } | null>(
    null,
  )

  // The check before a start: of one video, or of the whole event without an id.
  // DE: Prüfung vor dem Start: eines Videos oder ohne ID des ganzen Events.
  const [checking, setChecking] = useState<{ id?: string } | null>(null)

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
      setChecking({ id })
    } else {
      findBall.mutate({ id, preset })
    }
  }

  // Files whose picture is still there; two or more make a match worth one start.
  // DE: Dateien, deren Bild noch da ist; ab zwei lohnt sich der gemeinsame Start.
  const usable = (videos.data ?? []).filter(
    (video) => !video.media_deleted && video.status !== 'failed',
  )
  function startAll() {
    if (usable.length === 1 || preset === 'cloud') {
      // The cloud asks for its price per video (DE: die Cloud nennt den Preis je Video).
      const next = usable.find((video) => video.status === 'calibrated')
      if (next) {
        start(next.id, 'process')
      } else {
        toast.info(t('process.cloudHint'))
      }
    } else {
      setChecking({})
    }
  }

  const reorder = useMutation({
    mutationFn: (changes: { id: string; position: number }[]) =>
      Promise.all(changes.map(({ id, position }) => videosApi.update(id, position))),
    onError: (error) => toast.error(error.message),
    // The order decides the score and the rally list too.
    // DE: Die Reihenfolge bestimmt auch Spielstand und Ballwechselliste.
    onSettled: () => {
      for (const key of ['videos', 'score', 'score-check', 'event-stats']) {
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
    <div
      className={cn('mt-4 space-y-4 rounded-lg', dropping && 'outline-dashed outline-2 outline-ring')}
      onDragOver={(drag) => {
        if (drag.dataTransfer.types.includes('Files')) {
          drag.preventDefault()
          setDropping(true)
        }
      }}
      onDragLeave={(drag) => {
        if (!drag.currentTarget.contains(drag.relatedTarget as Node | null)) {
          setDropping(false)
        }
      }}
      onDrop={(drag) => {
        if (drag.dataTransfer.files.length > 0) {
          drag.preventDefault()
          uploadVideos(eventId, drag.dataTransfer.files)
        }
        setDropping(false)
      }}
    >
      {/* Without videos the empty state below already names the first step.
          DE: Ohne Videos nennt schon der Leerzustand unten den ersten Schritt. */}
      {event && videos.data && videos.data.length > 0 && (
        <ReadinessCard
          event={event}
          videos={videos.data}
          processing={videos.data.some((video) => isProcessing(video.id))}
          onUpload={() => fileRef.current?.click()}
          onEditEvent={onEditEvent}
          onProcess={startAll}
          onPlay={onOpenVideo}
        />
      )}
      <div className="flex flex-wrap items-center gap-2">
        <Button onClick={() => fileRef.current?.click()}>
          <Upload size={16} />
          {t('event.upload')}
        </Button>
        <input
          ref={fileRef}
          type="file"
          accept="video/*"
          multiple
          className="hidden"
          onChange={(event) => {
            uploadVideos(eventId, event.target.files ?? [])
            event.target.value = ''
          }}
        />
        <Select className="w-40 min-w-0" aria-label={t('event.preset')} value={preset} onChange={(event) => setPreset(event.target.value)}>
          <option value="fast">{t('preset.fast')}</option>
          <option value="balanced">{t('preset.balanced')}</option>
          <option value="accurate">{t('preset.accurate')}</option>
          <option value="eco">{t('preset.eco')}</option>
          <option value="cloud">{t('preset.cloud')}</option>
        </Select>
        {usable.length > 1 && (
          <Button variant="outline" disabled={preset === 'cloud'} onClick={startAll}>
            <Cpu size={16} />
            {t('process.all')}
          </Button>
        )}
        <span className="hidden text-sm text-muted-foreground xl:inline">{t('event.dropHint')}</span>
        {videos.data?.some((video) => video.status === 'processed') && (
          <Button variant="outline" className="sm:ml-auto" onClick={onOpenStats}>
            <ChartColumn size={16} />
            {t('event.openStats')}
          </Button>
        )}
      </div>
      {preset === 'eco' && (
        <p className="max-w-2xl text-sm text-muted-foreground">{t('event.ecoHint')}</p>
      )}

      {preset === 'cloud' && usable.length > 1 && (
        <p className="max-w-2xl text-sm text-muted-foreground">{t('process.cloudHint')}</p>
      )}

      {checking && event && (
        <ProcessDialog
          event={event}
          teams={teams}
          videos={videos.data ?? []}
          videoId={checking.id}
          preset={preset}
          onClose={() => setChecking(null)}
        />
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

      {uploads.length > 0 && (
        <div className="space-y-3 rounded-lg border border-border bg-card p-3">
          {uploads.map((item) => (
            <div key={item.id} className="space-y-2">
              <div className="flex items-center gap-3 text-sm">
                <span className="min-w-0 flex-1 truncate">{item.name}</span>
                <span className="text-muted-foreground tabular-nums">
                  {item.progress === null
                    ? t('event.uploadWaiting')
                    : item.progress < 100
                      ? `${Math.floor(item.progress)} %`
                      : t('event.uploadStoring')}
                </span>
                <Button size="sm" variant="outline" onClick={item.cancel}>
                  {t('common.cancel')}
                </Button>
              </div>
              {item.progress !== null && <Progress value={item.progress} />}
            </div>
          ))}
          <p className="text-xs text-muted-foreground">{t('event.uploadHint')}</p>
        </div>
      )}

      {videos.data && videos.data.length > 0 ? (
        <div className="space-y-2">
          {[...videos.data]
            .sort((a, b) => a.order_index - b.order_index)
            .map((video, index, list) => (
              <VideoRow
                key={video.id}
                eventId={eventId}
                video={video}
                jobs={jobsFor(video.id)}
                processing={isProcessing(video.id)}
                onPlay={() => onOpenVideo(video.id)}
                onProcess={() => start(video.id, 'process')}
                onFindBall={() => start(video.id, 'ball')}
                onMoveUp={
                  index > 0 && !reorder.isPending ? () => move(video, -1) : undefined
                }
                onMoveDown={
                  index < list.length - 1 && !reorder.isPending ? () => move(video, 1) : undefined
                }
                onDeleteMedia={async () => {
                  if (await confirmAction(t('event.confirmDeleteMedia'), t('event.deleteMediaYes'))) {
                    deleteMedia.mutate(video.id)
                  }
                }}
                onDelete={async () => {
                  if (await confirmAction(t('confirm.deleteVideo'), t('common.delete'))) {
                    remove.mutate(video.id)
                  }
                }}
              />
            ))}
        </div>
      ) : videos.isPending ? (
        <p className="text-muted-foreground">{t('common.loading')}</p>
      ) : videos.isError ? (
        <ErrorState error={videos.error} onRetry={() => void videos.refetch()} />
      ) : (
        <EmptyState text={t('event.noVideos')}>
          <Button onClick={() => fileRef.current?.click()}>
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
