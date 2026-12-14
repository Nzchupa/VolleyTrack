import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Minimap } from '@/features/player/Minimap'
import { ralliesApi, videosApi } from '@/lib/api'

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

  const fps = firstVideo?.fps ?? 25
  const selectedRally = rallies.data?.find((rally) => rally.id === selected)

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_260px]">
      <table className="text-sm">
        <thead>
          <tr className="border-b border-border text-left text-muted-foreground">
            <th className="p-2">{t('rallies.no')}</th>
            <th className="p-2">{t('rallies.start')}</th>
            <th className="p-2">{t('rallies.duration')}</th>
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
