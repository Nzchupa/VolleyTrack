import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeftRight, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { scoreApi, videosApi, type Video } from '@/lib/api'
import { formatClock } from '@/lib/format'

import { frameAt } from './overlayFrames'
import { missingSwitches } from './sideSwitches'

interface SideSwitchesProps {
  video: Video
  fps: number
  currentTime: number
  onSeek: (time: number) => void
}

/** Moments where the teams change halves inside this video. */
export function SideSwitches({ video, fps, currentTime, onSeek }: SideSwitchesProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const score = useQuery({
    queryKey: ['score', video.event_id],
    queryFn: () => scoreApi.event(video.event_id),
  })
  const switches = video.side_switches ?? []
  const suggested = missingSwitches(score.data?.rallies ?? [], video.id, switches)

  const save = useMutation({
    mutationFn: (frames: number[]) => videosApi.setSideSwitches(video.id, frames),
    onSuccess: (saved) => {
      queryClient.setQueryData(['video', video.id], saved)
      for (const key of ['videos', 'jobs', 'heatmap', 'anchors', 'lineups']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      toast.success(t(video.status === 'processed' ? 'sides.savedRecompute' : 'common.saved'))
    },
    onError: (error) => toast.error(error.message),
  })
  const add = (frame: number) => save.mutate([...switches, frame])

  return (
    <div className="space-y-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Button
          size="sm"
          variant="outline"
          disabled={save.isPending}
          title={t('sides.hint')}
          onClick={() => add(frameAt(currentTime, fps))}
        >
          <ArrowLeftRight size={14} aria-hidden />
          {t('sides.here')}
        </Button>
        {switches.map((frame) => {
          const time = formatClock(frame / fps)
          return (
            <span key={frame} className="flex items-center rounded-md border border-border">
              <button
                type="button"
                className="min-h-11 rounded px-2 tabular-nums hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-8"
                aria-label={t('sides.goTo', { time })}
                onClick={() => onSeek(frame / fps)}
              >
                {time}
              </button>
              <button
                type="button"
                className="flex min-h-11 min-w-11 items-center justify-center rounded text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-8 lg:min-w-8"
                aria-label={t('sides.remove', { time })}
                disabled={save.isPending}
                onClick={() => save.mutate(switches.filter((item) => item !== frame))}
              >
                <X size={14} aria-hidden />
              </button>
            </span>
          )
        })}
      </div>
      {suggested.map(({ setNo, frame }) => (
        <div key={setNo} className="flex flex-wrap items-center gap-2 text-muted-foreground">
          <span>{t('sides.suggest', { no: setNo, time: formatClock(frame / fps) })}</span>
          <Button size="sm" variant="outline" disabled={save.isPending} onClick={() => add(frame)}>
            {t('sides.accept')}
          </Button>
        </div>
      ))}
    </div>
  )
}
