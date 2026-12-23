import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Play } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Select } from '@/components/ui/select'
import { Minimap } from '@/features/player/Minimap'
import { scoreApi, teamsApi } from '@/lib/api'
import { formatClock } from '@/lib/format'

import { RotationTable } from './RotationTable'

interface FormationTabProps {
  eventId: string
  /** Opens the videos of the event, where the missing step is done. */
  onOpenVideos: () => void
  /** Opens a video in the player at a time in seconds. */
  onWatch: (videoId: string, time: number) => void
}

/** Where the players stand when a rally starts, for every rally of the event. */
export function FormationTab({ eventId, onOpenVideos, onWatch }: FormationTabProps) {
  const { t } = useTranslation()
  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const [rallyId, setRallyId] = useState('')
  const [servingId, setServingId] = useState('')

  if (score.isError && !score.data) {
    return <ErrorState error={score.error} onRetry={() => void score.refetch()} />
  }
  if (score.isPending) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }

  // Numbers stay those of the rally list, also when only one team's serves are shown.
  // DE: Die Nummern bleiben die der Ballwechselliste, auch gefiltert.
  const all = (score.data.rallies ?? []).map((rally, index) => ({ rally, no: index + 1 }))
  if (all.length === 0) {
    return (
      <EmptyState text={t('rallies.empty')}>
        <Button onClick={onOpenVideos}>{t('event.toVideos')}</Button>
      </EmptyState>
    )
  }

  const teamName = (id: string | null) => teams.data?.find((team) => team.id === id)?.name ?? '—'
  const serving = [score.data.team_a_id, score.data.team_b_id].filter((id): id is string => !!id)
  const shown = servingId ? all.filter(({ rally }) => rally.serving_team_id === servingId) : all
  const index = Math.max(
    0,
    shown.findIndex(({ rally }) => rally.id === rallyId),
  )
  const current = shown[index]?.rally
  const start = current ? current.frame_start / current.fps : 0

  return (
    <div className="mt-4 space-y-8">
      <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
        <div className="space-y-4">
          {serving.length > 0 && (
            <div className="space-y-2">
              <Label htmlFor="formation-serving">{t('rallies.serving')}</Label>
              <Select
                id="formation-serving"
                className="max-w-xs"
                value={servingId}
                onChange={(event) => setServingId(event.target.value)}
              >
                <option value="">{t('formation.anyTeam')}</option>
                {serving.map((id) => (
                  <option key={id} value={id}>
                    {teamName(id)}
                  </option>
                ))}
              </Select>
            </div>
          )}
          {current ? (
            <>
              <div className="space-y-2">
                <Label htmlFor="formation-rally">{t('formation.rally')}</Label>
                <div className="flex max-w-md gap-2">
                  <Button
                    size="icon"
                    variant="outline"
                    disabled={index === 0}
                    aria-label={t('player.previousRally')}
                    onClick={() => setRallyId(shown[index - 1].rally.id)}
                  >
                    <ChevronLeft size={18} />
                  </Button>
                  <Select
                    id="formation-rally"
                    className="min-w-0"
                    value={current.id}
                    onChange={(event) => setRallyId(event.target.value)}
                  >
                    {shown.map(({ rally, no }) => (
                      <option key={rally.id} value={rally.id}>
                        {[
                          `№${no}`,
                          rally.set_no && t('formation.set', { no: rally.set_no }),
                          formatClock(rally.frame_start / rally.fps),
                          rally.serving_team_id &&
                            t('formation.serves', { team: teamName(rally.serving_team_id) }),
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </option>
                    ))}
                  </Select>
                  <Button
                    size="icon"
                    variant="outline"
                    disabled={index === shown.length - 1}
                    aria-label={t('player.nextRally')}
                    onClick={() => setRallyId(shown[index + 1].rally.id)}
                  >
                    <ChevronRight size={18} />
                  </Button>
                </div>
              </div>
              <Button variant="outline" size="sm" onClick={() => onWatch(current.video_id, start)}>
                <Play size={14} aria-hidden />
                {t('rallies.watch')}
              </Button>
              <p className="text-sm text-muted-foreground">{t('formation.note')}</p>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">{t('formation.noServes')}</p>
          )}
        </div>

        {current && (
          <div className="mx-auto w-full max-w-xs">
            <Minimap videoId={current.video_id} fps={current.fps} currentTime={start} />
          </div>
        )}
      </div>
      <RotationTable score={score.data} />
    </div>
  )
}
