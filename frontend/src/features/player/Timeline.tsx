import { useRef } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { confirmAction } from '@/components/confirm'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { ralliesApi, teamsApi, type Rally } from '@/lib/api'
import { formatClock } from '@/lib/format'

interface TimelineProps {
  videoId: string
  fps: number
  currentTime: number
  durationS: number
  onSeek: (time: number) => void
}

export function Timeline({ videoId, fps, currentTime, durationS, onSeek }: TimelineProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const barRef = useRef<HTMLDivElement>(null)

  const rallies = useQuery({ queryKey: ['rallies', videoId], queryFn: () => ralliesApi.list(videoId) })

  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const teamColor = new Map((teams.data ?? []).map((team) => [team.id, team.color_primary]))
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['rallies', videoId] })
    void queryClient.invalidateQueries({ queryKey: ['score'] })
  }

  const add = useMutation({
    mutationFn: () => {
      const frame = Math.round(currentTime * fps)
      return ralliesApi.create(videoId, Math.max(0, frame - Math.round(fps)), frame + Math.round(fps))
    },
    onSuccess: refresh,
    onError: (error) => toast.error(error.message),
  })

  const remove = useMutation({
    mutationFn: (id: string) => ralliesApi.remove(id),
    onSuccess: refresh,
    onError: (error) => toast.error(error.message),
  })

  function seek(event: React.MouseEvent) {
    const rect = barRef.current?.getBoundingClientRect()
    if (!rect || durationS <= 0) {
      return
    }
    const ratio = (event.clientX - rect.left) / rect.width
    onSeek(Math.max(0, Math.min(durationS, ratio * durationS)))
  }

  const ordered = [...(rallies.data ?? [])].sort((a, b) => a.frame_start - b.frame_start)
  const frame = currentTime * fps
  const current = ordered.find((rally) => rally.frame_start <= frame && frame <= rally.frame_end)

  const totalFrames = Math.max(1, Math.round(durationS * fps))
  const position = (rally: Rally) => ({
    left: `${(rally.frame_start / totalFrames) * 100}%`,
    width: `${((rally.frame_end - rally.frame_start) / totalFrames) * 100}%`,
  })

  return (
    <div>
      <div className="mb-1 flex items-center justify-between">
        <span className="text-sm text-muted-foreground">{t('timeline.rallies')}</span>
        <Button size="sm" variant="outline" onClick={() => add.mutate()}>
          <Plus size={14} />
          {t('timeline.addRally')}
        </Button>
      </div>

      {rallies.isError && !rallies.data && (
        <ErrorState error={rallies.error} onRetry={() => void rallies.refetch()} />
      )}
      <div
        ref={barRef}
        onClick={seek}
        className="relative h-8 cursor-pointer rounded-md bg-muted"
      >
        {rallies.data?.map((rally) => (
          <div
            key={rally.id}
            className="absolute top-0 h-full"
            style={position(rally)}
            title={t('timeline.rally')}
          >
            <div className="h-full w-full rounded-sm bg-primary opacity-60" />
            {rally.point_team_id && teamColor.get(rally.point_team_id) && (
              // Bottom stripe in the colour of the team that won the point (owner's data).
              // DE: Unterer Streifen in der Farbe des Teams, das den Punkt gewann.
              <div
                className="absolute bottom-0 left-0 h-1.5 w-full rounded-b-sm"
                style={{ backgroundColor: teamColor.get(rally.point_team_id) }}
              />
            )}
          </div>
        ))}

        <div
          className="pointer-events-none absolute top-0 h-full w-0.5 bg-foreground"
          style={{ left: `${(currentTime / Math.max(durationS, 0.001)) * 100}%` }}
        />
      </div>

      {/* Actions for the rally under the playhead: the bars are too narrow for a button and
          touch screens have no hover.
          DE: Aktionen für den Ballwechsel an der Abspielposition: Balken sind zu schmal für
          einen Knopf, und Touchscreens kennen kein Hover. */}
      {current && (
        <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-sm">
          <span className="tabular-nums">
            {t('timeline.current', {
              no: ordered.indexOf(current) + 1,
              from: formatClock(current.frame_start / fps),
              to: formatClock(current.frame_end / fps),
            })}
          </span>
          <Button
            size="sm"
            variant="outline"
            disabled={remove.isPending}
            onClick={async () => {
              if (await confirmAction(t('confirm.deleteRally'), t('common.delete'))) {
                remove.mutate(current.id)
              }
            }}
          >
            <Trash2 size={14} />
            {t('timeline.deleteRally')}
          </Button>
        </div>
      )}
    </div>
  )
}
