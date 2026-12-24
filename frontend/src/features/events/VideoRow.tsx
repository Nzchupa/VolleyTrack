import {
  ArrowDown,
  ArrowUp,
  CircleDot,
  Cpu,
  Eraser,
  EllipsisVertical,
  ListVideo,
  Play,
  Ruler,
  Trash2,
} from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router-dom'

import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Menu, type MenuItem } from '@/components/ui/menu'
import { ProcessingRing } from '@/features/jobs/ProcessingRing'
import { latestByStage } from '@/features/jobs/stages'
import type { Job, Video } from '@/lib/api'
import { formatClock } from '@/lib/format'

const STATUS_VARIANT: Record<string, 'default' | 'secondary' | 'muted' | 'destructive'> = {
  imported: 'muted',
  proxy_ready: 'secondary',
  calibrated: 'secondary',
  processing: 'default',
  processed: 'default',
  failed: 'destructive',
}

interface VideoRowProps {
  eventId: string
  video: Video
  jobs: Job[]
  processing: boolean
  onPlay: () => void
  onProcess: () => void
  onFindBall: () => void
  /** Missing where the video cannot move further. */
  onMoveUp?: () => void
  onMoveDown?: () => void
  onDeleteMedia: () => void
  onDelete: () => void
}

/** One video of an event: the next step as a button, everything else in a menu. */
export function VideoRow({
  eventId,
  video,
  jobs,
  processing,
  onPlay,
  onProcess,
  onFindBall,
  onMoveUp,
  onMoveDown,
  onDeleteMedia,
  onDelete,
}: VideoRowProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  const base = `/events/${eventId}/videos/${video.id}`
  const readable = video.status !== 'imported' && video.status !== 'failed'
  // A failed file may have failed late, after calibration, so trying again stays possible.
  // DE: Eine Datei kann auch erst nach der Kalibrierung scheitern; erneut versuchen geht.
  const canProcess = !['imported', 'proxy_ready'].includes(video.status) && !processing
  const next =
    video.status === 'proxy_ready'
      ? 'calibrate'
      : video.status === 'calibrated' && !processing
        ? 'process'
        : readable
          ? 'play'
          : null

  const unsettled = Object.values(latestByStage(jobs)).some(
    (job) => job && ['queued', 'running', 'failed'].includes(job.status),
  )

  const items: (MenuItem | false | undefined)[] = [
    next !== 'play' && {
      key: 'play',
      label: t('event.play'),
      icon: <Play size={16} aria-hidden />,
      onSelect: onPlay,
    },
    next !== 'calibrate' && {
      key: 'calibrate',
      label: t('event.calibrateAgain'),
      icon: <Ruler size={16} aria-hidden />,
      onSelect: () => navigate(`${base}/calibrate`),
    },
    {
      key: 'editor',
      label: t('event.editor'),
      icon: <ListVideo size={16} aria-hidden />,
      onSelect: () => navigate(`${base}/editor`),
    },
    next !== 'process' && {
      key: 'process',
      label: t(video.status === 'processed' ? 'event.processAgain' : 'event.process'),
      icon: <Cpu size={16} aria-hidden />,
      disabled: !canProcess,
      hint: processing ? t('event.processing') : undefined,
      onSelect: onProcess,
    },
    video.status === 'processed' &&
      !video.media_deleted && {
        key: 'ball',
        label: t('event.findBall'),
        icon: <CircleDot size={16} aria-hidden />,
        disabled: processing,
        hint: t('event.findBallHint'),
        onSelect: onFindBall,
      },
    onMoveUp && {
      key: 'up',
      label: t('event.moveUp'),
      icon: <ArrowUp size={16} aria-hidden />,
      onSelect: onMoveUp,
    },
    onMoveDown && {
      key: 'down',
      label: t('event.moveDown'),
      icon: <ArrowDown size={16} aria-hidden />,
      onSelect: onMoveDown,
    },
    !video.media_deleted && {
      key: 'media',
      label: t('event.deleteMedia'),
      hint: t('event.deleteMediaHint'),
      icon: <Eraser size={16} aria-hidden />,
      destructive: true,
      onSelect: onDeleteMedia,
    },
    {
      key: 'delete',
      label: t('event.deleteVideo'),
      icon: <Trash2 size={16} aria-hidden />,
      destructive: true,
      onSelect: onDelete,
    },
  ]

  const facts = [
    video.width && video.height ? `${video.width}×${video.height}` : null,
    video.duration_s ? formatClock(video.duration_s) : null,
    video.media_deleted ? t('event.noMedia') : null,
  ].filter(Boolean)

  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card p-3">
      <div className="min-w-0 flex-1 basis-40">
        <div className="truncate text-sm font-medium" title={video.original_filename}>
          {video.original_filename}
        </div>
        <div className="text-xs text-muted-foreground tabular-nums">{facts.join(' · ')}</div>
      </div>
      {/* At rest the badge says it all.  DE: Im Ruhezustand sagt das Badge alles. */}
      {unsettled && <ProcessingRing jobs={jobs} />}
      <Badge variant={STATUS_VARIANT[video.status] ?? 'muted'}>
        {t(`event.videoStatus.${video.status}`, { defaultValue: video.status })}
      </Badge>
      <div className="ml-auto flex items-center gap-1">
        {next === 'calibrate' && (
          <Link to={`${base}/calibrate`} className={buttonVariants({ size: 'sm' })}>
            {t('event.calibrate')}
          </Link>
        )}
        {next === 'process' && (
          <Button size="sm" onClick={onProcess}>
            {t('event.process')}
          </Button>
        )}
        {next === 'play' && (
          <Button size="sm" variant="outline" onClick={onPlay}>
            <Play size={14} aria-hidden />
            {t('event.play')}
          </Button>
        )}
        <Menu
          label={t('event.videoActions', { name: video.original_filename })}
          trigger={<EllipsisVertical size={18} aria-hidden />}
          items={items.filter((item): item is MenuItem => Boolean(item))}
        />
      </div>
    </div>
  )
}
