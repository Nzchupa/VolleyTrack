import { useEffect, useMemo, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'

import { BackButton } from '@/components/BackButton'
import { ErrorState } from '@/components/ErrorState'
import { toast } from 'sonner'

import { AnchorsPanel } from '@/features/calibration/AnchorsPanel'
import {
  anchorLabel,
  type DraftAnchor,
  type ResolvedAnchor,
} from '@/features/calibration/anchors'
import { CourtDiagram } from '@/features/calibration/CourtDiagram'
import { FrameCanvas } from '@/features/calibration/FrameCanvas'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import {
  anchorsApi,
  calibrationApi,
  eventsApi,
  notReady,
  teamsApi,
  videosApi,
  type PlayerAnchor,
} from '@/lib/api'
import { COURT_POINTS, NET_Y_M, courtZone, projectPoint } from '@/lib/court'

interface PlacedPoint {
  x_px: number
  y_px: number
}

type Mode = 'court' | 'players'

function toDraft(anchor: PlayerAnchor): DraftAnchor {
  return {
    key: anchor.id,
    x_px: anchor.x_px,
    y_px: anchor.y_px,
    // A saved team equal to the side's team stays "auto", so a later side change follows.
    team_id: anchor.team_id ?? '',
    number: anchor.number === null ? '' : String(anchor.number),
    libero: anchor.libero,
    savedZone: anchor.zone,
  }
}

let draftCounter = 0

export default function CalibrationPage() {
  const { eventId, videoId } = useParams<{
    eventId: string
    videoId: string
  }>()
  const { t } = useTranslation()
  const [frameIdx, setFrameIdx] = useState(0)
  const [selectedName, setSelectedName] = useState<string | null>(null)
  const [placedPoints, setPlacedPoints] = useState<Record<string, PlacedPoint>>({})
  const [nearSideTeamId, setNearSideTeamId] = useState('')
  const [mode, setMode] = useState<Mode>('court')
  // Players clicked but not saved yet, per frame: moving the slider must not lose them.
  // DE: Angeklickte, noch nicht gespeicherte Spieler je Frame; der Regler verwirft sie nicht.
  const [unsaved, setUnsaved] = useState<Record<number, DraftAnchor[]>>({})
  const queryClient = useQueryClient()

  const video = useQuery({
    queryKey: ['video', videoId],
    queryFn: () => videosApi.get(videoId!),
  })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const eventVideos = useQuery({
    queryKey: ['videos', eventId],
    queryFn: () => videosApi.list(eventId!),
  })
  const event = useQuery({
    queryKey: ['event', eventId],
    queryFn: () => eventsApi.get(eventId!),
  })
  const anchors = useQuery({
    queryKey: ['anchors', videoId],
    queryFn: () => anchorsApi.list(videoId!),
  })
  // Saved calibration (404 when the video has none yet).
  const saved = useQuery({
    queryKey: ['calibration', videoId],
    queryFn: () => calibrationApi.get(videoId!),
    retry: false,
  })

  // Show the saved points, so a single one can be corrected without redoing all; points
  // the user is placing are never replaced.
  // DE: Gespeicherte Punkte zeigen; Punkte, die gerade gesetzt werden, bleiben.
  const touched = useRef(false)
  useEffect(() => {
    if (touched.current || !saved.data) {
      return
    }
    const points: Record<string, PlacedPoint> = {}
    for (const [name, [x_px, y_px]] of Object.entries(saved.data.points)) {
      points[name] = { x_px, y_px }
    }
    setPlacedPoints(points)
    setFrameIdx(saved.data.frame_idx)
    setNearSideTeamId(saved.data.near_side_team_id ?? '')
  }, [saved.data])

  const width = video.data?.width ?? 1280
  const height = video.data?.height ?? 720
  const frameCount = Math.round((video.data?.duration_s ?? 0) * (video.data?.fps ?? 25))
  const lastFrame = Math.max(0, frameCount - 1)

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
      calibrationApi.preview(videoId!, {
        frame_idx: frameIdx,
        points: pointsDict,
        width,
        height,
      }),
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
    onSuccess: (calibration) => {
      touched.current = false
      toast.success(t('common.saved'))
      queryClient.setQueryData(['calibration', videoId], calibration)
      void queryClient.invalidateQueries({ queryKey: ['anchors', videoId] })
    },
    onError: (error) => toast.error(error.message),
  })

  const savedDrafts = useMemo(
    () => (anchors.data ?? []).filter((a) => a.frame_idx === frameIdx).map(toDraft),
    [anchors.data, frameIdx],
  )
  const drafts = unsaved[frameIdx] ?? savedDrafts
  const dirty = frameIdx in unsaved

  function changeDrafts(change: (drafts: DraftAnchor[]) => DraftAnchor[]) {
    setUnsaved((prev) => ({ ...prev, [frameIdx]: change(prev[frameIdx] ?? savedDrafts) }))
  }

  function forgetDrafts(frame: number) {
    setUnsaved((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([key]) => Number(key) !== frame)),
    )
  }

  // Frames with clicked players, saved or not, so an unsaved one can be found again.
  // DE: Frames mit angeklickten Spielern, gespeichert oder nicht.
  const savedFrames = useMemo(
    () =>
      [
        ...new Set([
          ...(anchors.data ?? []).map((a) => a.frame_idx),
          ...Object.keys(unsaved).map(Number),
        ]),
      ].sort((a, b) => a - b),
    [anchors.data, unsaved],
  )
  const homography = preview.data?.homography ?? saved.data?.homography ?? null
  const calibrated = Boolean(saved.data) || save.isSuccess
  const sideTeams = useMemo(() => {
    const eventTeams = [event.data?.team_a_id, event.data?.team_b_id].filter((id): id is string =>
      Boolean(id),
    )
    if (!nearSideTeamId || !eventTeams.includes(nearSideTeamId)) {
      return { near: null, far: null }
    }
    return {
      near: nearSideTeamId,
      far: eventTeams.find((id) => id !== nearSideTeamId) ?? null,
    }
  }, [event.data, nearSideTeamId])

  const resolved: ResolvedAnchor[] = useMemo(
    () =>
      drafts.map((draft) => {
        if (!homography) {
          return {
            ...draft,
            side: null,
            zone: null,
            effectiveTeamId: draft.team_id || null,
          }
        }
        const { x_m, y_m } = projectPoint(homography, draft.x_px, draft.y_px)
        const side = y_m < NET_Y_M ? 'near' : 'far'
        return {
          ...draft,
          side,
          // The server's zone (all six matched together) until clicks change; then a
          // quick estimate from the position alone.
          zone: !dirty && draft.savedZone !== null ? draft.savedZone : courtZone(x_m, y_m),
          effectiveTeamId: draft.team_id || sideTeams[side],
        }
      }),
    [drafts, homography, sideTeams, dirty],
  )

  const replaceAnchors = (frame: number, anchorsNow: PlayerAnchor[]) => {
    queryClient.setQueryData<PlayerAnchor[]>(['anchors', videoId], (prev) => [
      ...(prev ?? []).filter((a) => a.frame_idx !== frame),
      ...anchorsNow,
    ])
    forgetDrafts(frame)
    void queryClient.invalidateQueries({ queryKey: ['anchors', videoId] })
  }

  const saveAnchors = useMutation({
    mutationFn: ({ frame, drafts }: { frame: number; drafts: DraftAnchor[] }) =>
      anchorsApi.save(
        videoId!,
        frame,
        drafts.map((draft) => ({
          x_px: draft.x_px,
          y_px: draft.y_px,
          team_id: draft.team_id || null,
          number: draft.number ? Number(draft.number) : null,
          libero: draft.libero,
        })),
      ),
    onSuccess: (result, { frame }) => {
      toast.success(t('calibration.players.saved', { count: result.length }))
      replaceAnchors(frame, result)
      void queryClient.invalidateQueries({ queryKey: ['lineups', videoId] })
    },
    onError: (error) => toast.error(error.message),
  })

  const deleteAnchors = useMutation({
    mutationFn: (frame: number) => anchorsApi.remove(videoId!, frame),
    onSuccess: (_result, frame) => replaceAnchors(frame, []),
    onError: (error) => toast.error(error.message),
  })

  const copyFrom = useMutation({
    mutationFn: (otherVideoId: string) => calibrationApi.copyFrom(videoId!, otherVideoId),
    // The copy replaces what is on screen; saving the old points would undo it.
    // DE: Die Kopie ersetzt die Anzeige; Speichern der alten Punkte höbe sie auf.
    onSuccess: (calibration) => {
      touched.current = false
      queryClient.setQueryData(['calibration', videoId], calibration)
      void queryClient.invalidateQueries({ queryKey: ['anchors', videoId] })
      toast.success(t('calibration.copied'))
    },
    onError: (error) => toast.error(error.message),
  })

  // 404 = not calibrated yet, which is where everybody starts.
  // DE: 404 = noch nicht kalibriert, der normale Anfang.
  const broken = [video, event, teams, anchors, saved].find(
    (query) => query.isError && !(query === saved && notReady(query.error)),
  )
  const error = preview.data?.reprojection_error_px
  const otherVideos = (eventVideos.data ?? []).filter((item) => item.id !== videoId)

  function placePoint(x_px: number, y_px: number) {
    if (mode === 'players') {
      draftCounter += 1
      changeDrafts((prev) => [
        ...prev,
        {
          key: `new-${draftCounter}`,
          x_px,
          y_px,
          team_id: '',
          number: '',
          libero: false,
          savedZone: null,
        },
      ])
      return
    }
    if (!selectedName) {
      return
    }
    touched.current = true
    setPlacedPoints((prev) => ({ ...prev, [selectedName]: { x_px, y_px } }))
    setSelectedName(null)
  }

  return (
    <div>
      <BackButton fallback={`/events/${eventId}`} />
      <h1 className="text-2xl font-bold md:text-3xl">{t('calibration.title')}</h1>

      {broken?.error && (
        <ErrorState error={broken.error} onRetry={() => void broken.refetch()} />
      )}

      <div className="mt-4 grid gap-6 lg:grid-cols-[1fr_260px]">
        <div className="min-w-0">
          <div className="mb-2 flex items-center gap-3">
            <span className="text-sm text-muted-foreground">{t('calibration.frame')}</span>
            <input
              type="range"
              min={0}
              max={lastFrame}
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
            markers={
              mode === 'players'
                ? resolved.map((anchor, index) => ({
                    x_px: anchor.x_px,
                    y_px: anchor.y_px,
                    label: anchorLabel(anchor, index),
                    far: anchor.side === 'far',
                  }))
                : undefined
            }
            clickable={mode === 'players' && calibrated}
            onPlace={placePoint}
          />

          <div className="mt-3 flex gap-2" role="tablist">
            {(['court', 'players'] as const).map((value) => (
              <button
                key={value}
                type="button"
                role="tab"
                aria-selected={mode === value}
                onClick={() => {
                  setMode(value)
                  setSelectedName(null)
                }}
                className={
                  mode === value
                    ? 'rounded-md bg-primary px-3 py-1.5 text-sm font-medium text-primary-foreground'
                    : 'rounded-md bg-secondary px-3 py-1.5 text-sm'
                }
              >
                {t(value === 'court' ? 'calibration.modeCourt' : 'calibration.modePlayers')}
              </button>
            ))}
          </div>

          {mode === 'players' && (
            <div className="mt-3">
              {calibrated ? (
                <AnchorsPanel
                  anchors={resolved}
                  teams={teams.data ?? []}
                  sideTeams={sideTeams}
                  savedFrames={savedFrames}
                  frameIdx={frameIdx}
                  saving={saveAnchors.isPending || deleteAnchors.isPending}
                  onChange={(key, patch) => {
                    changeDrafts((prev) => prev.map((d) => (d.key === key ? { ...d, ...patch } : d)))
                  }}
                  onRemove={(key) => {
                    changeDrafts((prev) => prev.filter((d) => d.key !== key))
                  }}
                  onSave={() => saveAnchors.mutate({ frame: frameIdx, drafts })}
                  onDeleteFrame={() => deleteAnchors.mutate(frameIdx)}
                  onGoToFrame={setFrameIdx}
                />
              ) : (
                <p className="text-sm text-warning">{t('calibration.players.needCalibration')}</p>
              )}
            </div>
          )}

          {mode === 'court' && (
            <>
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
                {preview.isError && (
                  <span role="alert" className="text-sm text-destructive">
                    {preview.error.message}
                  </span>
                )}
                {Object.keys(pointsDict).length === 4 && !preview.isError && (
                  <span className="text-sm text-muted-foreground">
                    {t('calibration.fewPoints')}
                  </span>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <Label className="whitespace-nowrap">{t('calibration.nearSideTeam')}</Label>
                  <Select
                    className="w-44"
                    value={nearSideTeamId}
                    onChange={(event) => {
                      touched.current = true
                      setNearSideTeamId(event.target.value)
                    }}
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
                    <span className="text-sm text-muted-foreground">
                      {t('calibration.copyFrom')}
                    </span>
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
            </>
          )}
        </div>

        <div className="space-y-3">
          <h2 className="text-lg font-semibold">{t('calibration.court')}</h2>
          <CourtDiagram
            placedNames={new Set(Object.keys(placedPoints))}
            selectedName={selectedName}
            players={
              mode === 'players' && homography
                ? resolved.map((anchor, index) => ({
                    ...projectPoint(homography, anchor.x_px, anchor.y_px),
                    label: anchorLabel(anchor, index),
                    far: anchor.side === 'far',
                  }))
                : undefined
            }
          />
          <p className="text-sm text-muted-foreground">
            {mode === 'players'
              ? t('calibration.players.count', { count: drafts.length })
              : t('calibration.placedCount', {
                  count: Object.keys(placedPoints).length,
                })}
          </p>
        </div>
      </div>
    </div>
  )
}
