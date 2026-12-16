import { useEffect, useMemo, useRef, useState } from 'react'

import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'

import { BackButton } from '@/components/BackButton'
import { toast } from 'sonner'

import { CourtDiagram } from '@/features/calibration/CourtDiagram'
import { FrameCanvas } from '@/features/calibration/FrameCanvas'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { calibrationApi, teamsApi, videosApi } from '@/lib/api'
import { COURT_POINTS } from '@/lib/court'

interface PlacedPoint {
  x_px: number
  y_px: number
}

export default function CalibrationPage() {
  const { eventId, videoId } = useParams<{ eventId: string; videoId: string }>()
  const { t } = useTranslation()
  const [frameIdx, setFrameIdx] = useState(0)
  const [selectedName, setSelectedName] = useState<string | null>(null)
  const [placedPoints, setPlacedPoints] = useState<Record<string, PlacedPoint>>({})
  const [nearSideTeamId, setNearSideTeamId] = useState('')

  const video = useQuery({ queryKey: ['video', videoId], queryFn: () => videosApi.get(videoId!) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const eventVideos = useQuery({ queryKey: ['videos', eventId], queryFn: () => videosApi.list(eventId!) })
  // Saved calibration (404 when the video has none yet).
  const saved = useQuery({
    queryKey: ['calibration', videoId],
    queryFn: () => calibrationApi.get(videoId!),
    retry: false,
  })

  // Load the saved points once, so a single point can be corrected without redoing all.
  const loadedSaved = useRef(false)
  useEffect(() => {
    if (loadedSaved.current || !saved.data) {
      return
    }
    loadedSaved.current = true
    const points: Record<string, PlacedPoint> = {}
    for (const [name, [x_px, y_px]] of Object.entries(saved.data.points)) {
      points[name] = { x_px, y_px }
    }
    setPlacedPoints((prev) => (Object.keys(prev).length > 0 ? prev : points))
    setFrameIdx(saved.data.frame_idx)
    setNearSideTeamId((prev) => prev || saved.data.near_side_team_id || '')
  }, [saved.data])

  const width = video.data?.width ?? 1280
  const height = video.data?.height ?? 720
  const maxFrames = Math.max(0, Math.round((video.data?.duration_s ?? 0) * (video.data?.fps ?? 25)))

  const pointsDict = useMemo(() => {
    const result: Record<string, [number, number]> = {}
    for (const [name, point] of Object.entries(placedPoints)) {
      result[name] = [point.x_px, point.y_px]
    }
    return result
  }, [placedPoints])

  const preview = useQuery({
    queryKey: ['calibration-preview', videoId, pointsDict, width, height],
    queryFn: () =>
      calibrationApi.preview(videoId!, { frame_idx: frameIdx, points: pointsDict, width, height }),
    enabled: Object.keys(pointsDict).length >= 4,
  })

  const save = useMutation({
    mutationFn: () =>
      calibrationApi.save(videoId!, {
        frame_idx: frameIdx,
        points: pointsDict,
        width,
        height,
        near_side_team_id: nearSideTeamId || null,
      }),
    onSuccess: () => toast.success(t('common.saved')),
    onError: (error) => toast.error(error.message),
  })

  const copyFrom = useMutation({
    mutationFn: (otherVideoId: string) => calibrationApi.copyFrom(videoId!, otherVideoId),
    onSuccess: () => toast.success(t('calibration.copied')),
    onError: (error) => toast.error(error.message),
  })

  const error = preview.data?.reprojection_error_px
  const otherVideos = (eventVideos.data ?? []).filter((item) => item.id !== videoId)

  function placePoint(x_px: number, y_px: number) {
    if (!selectedName) {
      return
    }
    setPlacedPoints((prev) => ({ ...prev, [selectedName]: { x_px, y_px } }))
    setSelectedName(null)
  }

  return (
    <div>
      <BackButton fallback={`/events/${eventId}`} />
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
            src={`/api/videos/${videoId}/frame?idx=${frameIdx}`}
            placedPoints={placedPoints}
            selectedName={selectedName}
            lines={preview.data?.lines}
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

          <div className="mt-4 flex flex-wrap items-center gap-4">
            {error !== undefined && (
              <span
                className={
                  error > 8 ? 'text-sm text-destructive' : 'text-sm text-muted-foreground'
                }
              >
                {t('calibration.error', { value: error.toFixed(2) })}
              </span>
            )}
            {Object.keys(pointsDict).length === 4 && (
              <span className="text-sm text-muted-foreground">{t('calibration.fewPoints')}</span>
            )}
            <div className="flex items-center gap-2">
              <Label className="whitespace-nowrap">{t('calibration.nearSideTeam')}</Label>
              <Select
                className="w-44"
                value={nearSideTeamId}
                onChange={(event) => setNearSideTeamId(event.target.value)}
              >
                <option value="">{t('events.noTeam')}</option>
                {teams.data?.map((team) => (
                  <option key={team.id} value={team.id}>
                    {team.name}
                  </option>
                ))}
              </Select>
            </div>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-2">
            <Button
              onClick={() => save.mutate()}
              disabled={Object.keys(pointsDict).length < 4 || save.isPending}
            >
              {t('common.save')}
            </Button>
            {otherVideos.length > 0 && (
              <>
                <span className="text-sm text-muted-foreground">{t('calibration.copyFrom')}</span>
                <Select
                  className="w-44"
                  defaultValue=""
                  onChange={(event) => {
                    if (event.target.value) {
                      copyFrom.mutate(event.target.value)
                    }
                  }}
                >
                  <option value="">{t('events.noTeam')}</option>
                  {otherVideos.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.original_filename}
                    </option>
                  ))}
                </Select>
              </>
            )}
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
