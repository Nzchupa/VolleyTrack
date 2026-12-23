import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Minimap } from '@/features/player/Minimap'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { ralliesApi, videosApi } from '@/lib/api'

interface FormationTabProps {
  eventId: string
  /** Opens the videos of the event, where the missing step is done. */
  onOpenVideos: () => void
}

export function FormationTab({ eventId, onOpenVideos }: FormationTabProps) {
  const { t } = useTranslation()
  const videos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId) })
  const firstVideo = videos.data?.[0]

  const rallies = useQuery({
    queryKey: ['rallies', firstVideo?.id],
    queryFn: () => ralliesApi.list(firstVideo!.id),
    enabled: !!firstVideo,
  })

  const [rallyId, setRallyId] = useState('')
  const fps = firstVideo?.fps ?? 25
  const rally = rallies.data?.find((item) => item.id === rallyId) ?? rallies.data?.[0]

  const failed = [videos, rallies].find((query) => query.isError && !query.data)
  if (failed?.error) {
    return <ErrorState error={failed.error} onRetry={() => void failed.refetch()} />
  }
  if (videos.isPending || (firstVideo && rallies.isPending)) {
    return <p className="mt-4 text-sm text-muted-foreground">{t('common.loading')}</p>
  }

  if (!rallies.data?.length) {
    return (
      <EmptyState text={t('rallies.empty')}>
        <Button onClick={onOpenVideos}>{t('event.toVideos')}</Button>
      </EmptyState>
    )
  }

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_260px]">
      <div className="space-y-2">
        <Label>{t('formation.rally')}</Label>
        <Select
          className="w-48"
          value={rallyId}
          onChange={(event) => setRallyId(event.target.value)}
        >
          <option value="">{t('formation.first')}</option>
          {rallies.data.map((item, index) => (
            <option key={item.id} value={item.id}>
              {t('rallies.no')} {index + 1}
            </option>
          ))}
        </Select>
        <p className="text-sm text-muted-foreground">{t('formation.note')}</p>
      </div>

      <div>
        {firstVideo && rally && (
          <Minimap videoId={firstVideo.id} fps={fps} currentTime={rally.frame_start / fps} />
        )}
      </div>
    </div>
  )
}
