import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Minimap } from '@/features/player/Minimap'
import { ralliesApi, teamsApi, videosApi } from '@/lib/api'

function mmss(seconds: number): string {
  const s = Math.round(seconds)
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export function RalliesTab({ eventId }: { eventId: string }) {
  const { t } = useTranslation()
  const [selected, setSelected] = useState<string | null>(null)

  const videos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId) })
  const firstVideo = videos.data?.[0]
  const rallies = useQuery({
    queryKey: ['rallies', firstVideo?.id],
    queryFn: () => ralliesApi.list(firstVideo!.id),
    enabled: !!firstVideo,
  })

  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const teamName = (id: string | null) => teams.data?.find((team) => team.id === id)?.name ?? '—'
  const fps = firstVideo?.fps ?? 25
  const selectedRally = rallies.data?.find((rally) => rally.id === selected)

  if (rallies.isSuccess && rallies.data.length === 0) {
    return (
      <div className="mt-4 rounded-lg border border-dashed border-border p-6 text-sm text-muted-foreground">
        {t('rallies.empty')}
      </div>
    )
  }

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_260px]">
      <table className="text-sm">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground">
            <th className="p-2">{t('rallies.no')}</th>
            <th className="p-2">{t('rallies.start')}</th>
            <th className="p-2">{t('rallies.duration')}</th>
            <th className="p-2">{t('rallies.serving')}</th>
          </tr>
        </thead>
        <tbody>
          {rallies.data?.map((rally, index) => (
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
              <td className="p-2 tabular-nums">{mmss(rally.frame_start / fps)}</td>
              <td className="p-2 tabular-nums">
                {((rally.frame_end - rally.frame_start) / fps).toFixed(1)} с
              </td>
              <td className="p-2">{teamName(rally.serving_team_id)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div>
        {selectedRally && firstVideo ? (
          <Minimap
            videoId={firstVideo.id}
            fps={fps}
            currentTime={selectedRally.frame_start / fps}
          />
        ) : (
          <p className="text-sm text-muted-foreground">{t('rallies.select')}</p>
        )}
      </div>
    </div>
  )
}
