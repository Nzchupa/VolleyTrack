import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Minimap } from '@/features/player/Minimap'
import { PointButtons } from '@/features/score/PointButtons'
import { scoreApi, teamsApi } from '@/lib/api'

function mmss(seconds: number): string {
  const s = Math.round(seconds)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export function RalliesTab({ eventId }: { eventId: string }) {
  const { t } = useTranslation()
  const [selected, setSelected] = useState<string | null>(null)

  // All rallies of the event in video order, with the derived score (SPEC §5.8a).
  // DE: Alle Ballwechsel der Veranstaltung in Videoreihenfolge, mit Spielstand.
  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const byId = new Map((teams.data ?? []).map((team) => [team.id, team]))
  const teamName = (id: string | null) => (id ? byId.get(id)?.name : undefined) ?? '—'
  const rallies = score.data?.rallies ?? []
  const pair = [byId.get(score.data?.team_a_id ?? ''), byId.get(score.data?.team_b_id ?? '')]
  const hasTeams = !score.data?.needs_teams && pair.every(Boolean)
  const selectedRally = rallies.find((rally) => rally.id === selected)

  if (score.isSuccess && rallies.length === 0) {
    return (
      <div className="mt-4 rounded-lg border border-dashed border-border p-6 text-sm text-muted-foreground">
        {t('rallies.empty')}
      </div>
    )
  }

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_260px]">
      <div className="space-y-2 overflow-x-auto">
        {hasTeams && score.data && score.data.sets.length > 0 && (
          <p className="text-sm">
            <span className="font-semibold">
              {t('score.match', { a: score.data.sets_won[0], b: score.data.sets_won[1] })}
            </span>{' '}
            <span className="text-muted-foreground">
              ({score.data.sets.map((set) => `${set.points[0]}:${set.points[1]}`).join(', ')})
            </span>
          </p>
        )}
        {!hasTeams && <p className="text-sm text-muted-foreground">{t('score.needsTeams')}</p>}
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground">
              <th className="p-2">{t('rallies.no')}</th>
              <th className="p-2">{t('rallies.start')}</th>
              <th className="p-2">{t('rallies.duration')}</th>
              <th className="p-2">{t('rallies.serving')}</th>
              {hasTeams && (
                <>
                  <th className="p-2">{t('rallies.set')}</th>
                  <th className="p-2">{t('rallies.score')}</th>
                  <th className="p-2">{t('rallies.point')}</th>
                </>
              )}
            </tr>
          </thead>
          <tbody>
            {rallies.map((rally, index) => (
              <tr
                key={rally.id}
                onClick={() => setSelected(rally.id)}
                className={
                  selected === rally.id
                    ? 'cursor-pointer bg-primary/10'
                    : 'cursor-pointer border-b border-border hover:bg-accent'
                }
              >
                <td className="p-2">{index + 1}</td>
                <td className="p-2 tabular-nums">{mmss(rally.frame_start / rally.fps)}</td>
                <td className="p-2 tabular-nums">
                  {((rally.frame_end - rally.frame_start) / rally.fps).toFixed(1)} с
                </td>
                <td className="p-2">{teamName(rally.serving_team_id)}</td>
                {hasTeams && (
                  <>
                    <td className="p-2 tabular-nums">{rally.set_no}</td>
                    <td className="p-2 tabular-nums">
                      {rally.points_after ? `${rally.points_after[0]}:${rally.points_after[1]}` : ''}
                    </td>
                    <td className="min-w-40 p-2">
                      <PointButtons
                        rallyId={rally.id}
                        pointTeamId={rally.point_team_id}
                        teams={pair}
                        size="sm"
                      />
                    </td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div>
        {selectedRally ? (
          <Minimap
            videoId={selectedRally.video_id}
            fps={selectedRally.fps}
            currentTime={selectedRally.frame_start / selectedRally.fps}
          />
        ) : (
          <p className="text-sm text-muted-foreground">{t('rallies.select')}</p>
        )}
      </div>
    </div>
  )
}
