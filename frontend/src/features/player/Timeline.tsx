import { useEffect, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { confirmAction } from '@/components/confirm'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { DERIVED_FROM_RALLIES } from '@/features/score/useRallyUpdate'
import { ralliesApi, teamsApi, type ActionTag, type Rally } from '@/lib/api'
import { formatClock } from '@/lib/format'
import { cn } from '@/lib/utils'

import { RallyBounds } from './RallyBounds'

interface TimelineProps {
  videoId: string
  fps: number
  currentTime: number
  durationS: number
  /** Frames where the teams change halves. */
  switches?: number[]
  /** Actions, drawn as short ticks; those found by the program are paler. */
  actions?: ActionTag[]
  onSeek: (time: number) => void
}

export function Timeline({ videoId, fps, currentTime, durationS, switches, actions, onSeek }: TimelineProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const barRef = useRef<HTMLDivElement>(null)

  const rallies = useQuery({ queryKey: ['rallies', videoId], queryFn: () => ralliesApi.list(videoId) })

  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const teamColor = new Map((teams.data ?? []).map((team) => [team.id, team.color_primary]))
  const refresh = () => {
    for (const key of [...DERIVED_FROM_RALLIES, 'notes']) {
      void queryClient.invalidateQueries({ queryKey: [key] })
    }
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
  const under = ordered.find((rally) => rally.frame_start <= frame && frame <= rally.frame_end)
  // The last rally stays open after its end, or its end could never be moved later.
  // DE: Der letzte Ballwechsel bleibt nach seinem Ende offen, sonst ließe sich das Ende nie
  // nach hinten schieben.
  const [openId, setOpenId] = useState<string | null>(null)
  useEffect(() => {
    if (under) {
      setOpenId(under.id)
    }
  }, [under])
  const current = under ?? ordered.find((rally) => rally.id === openId)
  const index = current ? ordered.indexOf(current) : -1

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

        {switches?.map((switched) => (
          <div
            key={switched}
            className="absolute top-0 h-full border-l-2 border-dashed border-foreground"
            style={{ left: `${(switched / totalFrames) * 100}%` }}
            title={t('sides.marker')}
          />
        ))}

        {actions?.filter((action) => action.kind !== 'none').map((action) => (
          <div
            key={action.id}
            className={cn(
              'pointer-events-none absolute top-0 h-2 w-0.5 bg-foreground',
              action.source === 'auto' && 'opacity-50',
            )}
            style={{ left: `${(action.frame_idx / totalFrames) * 100}%` }}
          />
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
              no: index + 1,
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
      {current && (
        <RallyBounds
          key={current.id}
          rally={current}
          min={(ordered[index - 1]?.frame_end ?? -1) + 1}
          max={(ordered[index + 1]?.frame_start ?? totalFrames + 1) - 1}
          fps={fps}
          currentTime={currentTime}
          onSeek={onSeek}
        />
      )}
    </div>
  )
}
