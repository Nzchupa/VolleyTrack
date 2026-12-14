import { useMemo, useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'

import { CourtDiagram } from '@/features/calibration/CourtDiagram'
import { FrameCanvas } from '@/features/calibration/FrameCanvas'
import { videosApi } from '@/lib/api'
import { COURT_POINTS } from '@/lib/court'

interface PlacedPoint {
  x_px: number
  y_px: number
}

export default function CalibrationPage() {
  const { videoId } = useParams<{ videoId: string }>()
  const { t } = useTranslation()
  const [frameIdx, setFrameIdx] = useState(0)
  const [selectedName, setSelectedName] = useState<string | null>(null)
  const [placedPoints, setPlacedPoints] = useState<Record<string, PlacedPoint>>({})

  const video = useQuery({ queryKey: ['video', videoId], queryFn: () => videosApi.get(videoId!) })

  const maxFrames = useMemo(() => {
    const duration = video.data?.duration_s ?? 0
    const fps = video.data?.fps ?? 25
    return Math.max(0, Math.round(duration * fps))
  }, [video.data])

  const frameUrl = `/api/videos/${videoId}/frame?idx=${frameIdx}`

  function placePoint(x_px: number, y_px: number) {
    if (!selectedName) {
      return
    }
    setPlacedPoints((prev) => ({ ...prev, [selectedName]: { x_px, y_px } }))
    setSelectedName(null)
  }

  return (
    <div>
      <h1 className="text-2xl font-bold md:text-3xl">{t('calibration.title')}</h1>

      <div className="mt-4 grid gap-6 lg:grid-cols-[1fr_260px]">
        <div>
          <div className="mb-2 flex items-center gap-3">
            <span className="text-sm text-muted-foreground">{t('calibration.frame')}</span>
            <input
              type="range"
              min={0}
              max={maxFrames}
              value={frameIdx}
              onChange={(event) => setFrameIdx(Number(event.target.value))}
              className="flex-1"
            />
            <span className="text-sm tabular-nums">{frameIdx}</span>
          </div>

          <FrameCanvas
            src={frameUrl}
            placedPoints={placedPoints}
            selectedName={selectedName}
            onPlace={placePoint}
          />

          <div className="mt-3 flex flex-wrap gap-2">
            {COURT_POINTS.map((point) => (
              <button
                key={point.name}
                type="button"
                onClick={() => setSelectedName(point.name)}
                className={
                  selectedName === point.name || placedPoints[point.name]
                    ? 'rounded-full bg-primary px-3 py-1 text-sm text-primary-foreground'
                    : 'rounded-full bg-secondary px-3 py-1 text-sm'
                }
              >
                {t(`calibration.points.${point.name}`)}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-3">
          <h2 className="text-lg font-semibold">{t('calibration.court')}</h2>
          <CourtDiagram
            placedNames={new Set(Object.keys(placedPoints))}
            selectedName={selectedName}
          />
          <p className="text-sm text-muted-foreground">
            {t('calibration.placedCount', { count: Object.keys(placedPoints).length })}
          </p>
        </div>
      </div>
    </div>
  )
}
