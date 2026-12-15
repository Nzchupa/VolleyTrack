import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { heatmapApi, statsApi, videosApi } from '@/lib/api'
import { HeatmapCanvas } from './HeatmapCanvas'

export function PlayersTab({ eventId }: { eventId: string }) {
  const { t } = useTranslation()
  const [selectedKey, setSelectedKey] = useState<string | null>(null)

  const stats = useQuery({ queryKey: ['event-stats', eventId], queryFn: () => statsApi.event(eventId) })
  const videos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId) })

  const players = Object.values(stats.data?.players ?? {})
  const selected = players.find((player) => player.key === selectedKey)
  const firstVideoId = videos.data?.[0]?.id
  const heatmap = useQuery({
    queryKey: ['heatmap', firstVideoId, selected?.track_id],
    queryFn: () => heatmapApi.get(firstVideoId!, selected!.track_id!),
    enabled: !!firstVideoId && !!selected?.track_id,
  })

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_260px]">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b border-border text-left text-muted-foreground">
              <th className="p-2">{t('players.track')}</th>
              <th className="p-2">{t('players.distance')}</th>
              <th className="p-2">{t('players.maxSpeed')}</th>
              <th className="p-2">{t('players.sprints')}</th>
            </tr>
          </thead>
          <tbody>
            {players.map((player) => (
              <tr
                key={player.key}
                onClick={() => setSelectedKey(player.key)}
                className={
                  selectedKey === player.key
                    ? 'cursor-pointer bg-primary/10'
                    : 'cursor-pointer border-b border-border hover:bg-accent'
                }
              >
                <td className="p-2">{player.label}</td>
                <td className="p-2 tabular-nums">{player.distance_m.toFixed(1)} м</td>
                <td className="p-2 tabular-nums">{(player.max_speed_mps * 3.6).toFixed(1)} км/год</td>
                <td className="p-2 tabular-nums">{player.sprints}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div>
        {selected?.track_id && heatmap.data ? (
          <HeatmapCanvas heatmap={heatmap.data.heatmap} />
        ) : (
          <p className="text-sm text-muted-foreground">{t('players.select')}</p>
        )}
      </div>
    </div>
  )
}
