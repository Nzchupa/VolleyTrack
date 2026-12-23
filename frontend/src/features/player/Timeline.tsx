import { useRef } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { ralliesApi, teamsApi, type Rally } from '@/lib/api'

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
            className="group absolute top-0 h-full"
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
            <button
              type="button"
              onClick={(event) => {
                event.stopPropagation()
                remove.mutate(rally.id)
              }}
              className="absolute -top-2 right-0 hidden rounded-full bg-destructive p-0.5 text-destructive-foreground group-hover:block"
              aria-label={t('common.delete')}
            >
              <Trash2 size={10} />
            </button>
          </div>
        ))}

        <div
          className="pointer-events-none absolute top-0 h-full w-0.5 bg-foreground"
          style={{ left: `${(currentTime / Math.max(durationS, 0.001)) * 100}%` }}
        />
      </div>
    </div>
  )
}
