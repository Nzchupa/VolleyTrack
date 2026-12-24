import { useEffect, useMemo, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { X } from 'lucide-react'
import { useNavigate, useParams } from 'react-router-dom'

import { BackButton } from '@/components/BackButton'
import { confirmAction } from '@/components/confirm'
import { ErrorState } from '@/components/ErrorState'
import { toast } from 'sonner'

import { AnchorsPanel } from '@/features/calibration/AnchorsPanel'
import {
  anchorLabel,
  type DraftAnchor,
  type ResolvedAnchor,
} from '@/features/calibration/anchors'
import { CalibrationAccuracy } from '@/features/calibration/CalibrationAccuracy'
import { CalibrationGuide } from '@/features/calibration/CalibrationGuide'
import { nextPoint } from '@/features/calibration/nextPoint'
import { CourtDiagram } from '@/features/calibration/CourtDiagram'
import { CourtSuggestion, type SuggestionState } from '@/features/calibration/CourtSuggestion'
import { FrameCanvas } from '@/features/calibration/FrameCanvas'
import { SuggestionsPanel } from '@/features/calibration/SuggestionsPanel'
import {
  matchSuggestions,
  numberChoices,
  type OpenSuggestion,
} from '@/features/calibration/suggestions'
import { canSearchFrom } from '@/features/calibration/hints'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import {
  anchorsApi,
  calibrationApi,
  eventsApi,
  notReady,
  startersApi,
  teamsApi,
  videosApi,
  type PlayerAnchor,
} from '@/lib/api'
import { COURT_POINTS, NET_Y_M, courtZone, projectPoint } from '@/lib/court'
import { formatClock } from '@/lib/format'
import { useLeaveGuard } from '@/lib/useLeaveGuard'
import { cn } from '@/lib/utils'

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

function newDraft(x_px: number, y_px: number, number = '', team_id = ''): DraftAnchor {
  draftCounter += 1
  return {
    key: `new-${draftCounter}`,
    x_px,
    y_px,
    team_id,
    number,
    libero: false,
    savedZone: null,
  }
}

// While the slider moves, suggestions are asked only for the frame it rests on.
// DE: Während der Regler läuft, werden Vorschläge nur für das Ruhebild geholt.
const SETTLE_MS = 300

export default function CalibrationPage() {
  const { eventId, videoId } = useParams<{
    eventId: string
    videoId: string
  }>()
  const { t } = useTranslation()
  const navigate = useNavigate()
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
  const [pointsDirty, setPointsDirty] = useState(false)
  // Counts changes, so an answer that comes late can tell that it is out of date.
  // DE: Zählt Änderungen, damit eine späte Antwort erkennt, dass sie überholt ist.
  const editRef = useRef(0)
  const touch = (value: boolean) => {
    editRef.current += 1
    touched.current = value
    setPointsDirty(value)
  }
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

  const placedNames = Object.keys(placedPoints)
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
      touch(false)
      setSuggestion(null)
      setSelectedName(null)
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
  const courtMap = preview.data ?? saved.data ?? null
  // Fewer than four points left: neither the lines nor the zone mean anything.
  // DE: Weniger als vier Punkte: weder Linien noch Zone bedeuten etwas.
  const visible = preview.data?.visible_polygon
  const calibrated = Boolean(saved.data) || save.isSuccess
  const sideTeams = useMemo(() => {
    const eventTeams = [event.data?.team_a_id, event.data?.team_b_id].filter((id): id is string =>
      Boolean(id),
    )
    if (!nearSideTeamId || !eventTeams.includes(nearSideTeamId)) {
      return { near: null, far: null }
    }
    const other = eventTeams.find((id) => id !== nearSideTeamId) ?? null
    // After a marked side switch the other team is the near one (swapped back by the next).
    // DE: Nach einem markierten Seitenwechsel steht das andere Team vorn.
    const passed = (video.data?.side_switches ?? []).filter((frame) => frame <= frameIdx).length
    return passed % 2 === 1
      ? { near: other, far: nearSideTeamId }
      : { near: nearSideTeamId, far: other }
  }, [event.data, nearSideTeamId, video.data?.side_switches, frameIdx])

  const resolved: ResolvedAnchor[] = useMemo(
    () =>
      drafts.map((draft) => {
        if (!courtMap) {
          return {
            ...draft,
            side: null,
            zone: null,
            effectiveTeamId: draft.team_id || null,
          }
        }
        const { x_m, y_m } = projectPoint(courtMap, draft.x_px, draft.y_px)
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
    [drafts, courtMap, sideTeams, dirty],
  )

  // Players and numbers the program found on this frame, offered for confirmation.
  // DE: Vom Programm in diesem Frame gefundene Spieler und Nummern, zur Bestätigung.
  const [settledFrame, setSettledFrame] = useState(frameIdx)
  useEffect(() => {
    const timer = setTimeout(() => setSettledFrame(frameIdx), SETTLE_MS)
    return () => clearTimeout(timer)
  }, [frameIdx])
  const starters = useQuery({
    queryKey: ['starters', videoId, settledFrame],
    queryFn: () => startersApi.get(videoId!, settledFrame),
    enabled: mode === 'players' && calibrated,
    refetchInterval: (query) =>
      ['queued', 'running'].includes(query.state.data?.status ?? '') ? 1500 : false,
  })
  const found = settledFrame === frameIdx ? starters.data : undefined
  const findStarters = useMutation({
    mutationFn: (frame: number) => startersApi.find(videoId!, frame),
    onSuccess: (result, frame) => {
      setDismissed((prev) => prev.filter((key) => !key.startsWith(`${frame}/`)))
      queryClient.setQueryData(['starters', videoId, frame], result)
      void queryClient.invalidateQueries({ queryKey: ['jobs'] })
    },
    onError: (error) => toast.error(error.message),
  })
  const [dismissed, setDismissed] = useState<string[]>([])
  const { open, hints, sureHints } = useMemo(() => {
    if (!courtMap || !found?.players?.length) {
      return { open: [], hints: {}, sureHints: {} }
    }
    const matched = matchSuggestions(
      found.players,
      resolved,
      (x_px, y_px) => projectPoint(courtMap, x_px, y_px),
      sideTeams,
    )
    return {
      ...matched,
      open: matched.open.filter((player) => !dismissed.includes(`${frameIdx}/${player.key}`)),
    }
  }, [courtMap, found, resolved, sideTeams, dismissed, frameIdx])
  const choices = (teamId: string | null) =>
    numberChoices(found?.known_numbers, teamId, resolved, open)

  // At the net the feet can seem to be on the other side; the program knows the player by
  // looks, so then the team is set instead of left to the side of the click.
  // DE: Am Netz scheinen die Füße manchmal auf der anderen Seite; das Programm erkennt den
  // Spieler am Aussehen, dann wird das Team gesetzt statt der Seite des Klicks überlassen.
  function suggestedDraft(player: OpenSuggestion, number: number | null): DraftAnchor {
    const byFeet =
      courtMap && projectPoint(courtMap, player.x_px, player.y_px).y_m >= NET_Y_M ? 'far' : 'near'
    return newDraft(
      player.x_px,
      player.y_px,
      number === null ? '' : String(number),
      byFeet === player.side ? '' : (player.teamId ?? ''),
    )
  }

  function acceptSuggestion(player: OpenSuggestion, number: number | null) {
    changeDrafts((prev) => [...prev, suggestedDraft(player, number)])
  }

  function acceptAll() {
    changeDrafts((prev) => [
      ...prev.map((draft) =>
        draft.key in sureHints ? { ...draft, number: String(sureHints[draft.key]) } : draft,
      ),
      ...open
        .filter((player) => player.sure)
        .map((player) => suggestedDraft(player, player.number)),
    ])
  }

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
      touch(false)
      setSuggestion(null)
      setSelectedName(null)
      queryClient.setQueryData(['calibration', videoId], calibration)
      void queryClient.invalidateQueries({ queryKey: ['anchors', videoId] })
      toast.success(t('calibration.copied'))
    },
    onError: (error) => toast.error(error.message),
  })

  // The court found from its lines, offered until the user saves, corrects or drops it.
  // DE: Das an den Linien gefundene Feld, angeboten bis zum Speichern, Ändern oder Verwerfen.
  const [suggestion, setSuggestion] = useState<SuggestionState | null>(null)
  const { mutate: searchCourt } = useMutation({
    mutationFn: (points: Record<string, [number, number]>) =>
      calibrationApi.suggest(videoId!, { frame_idx: frameIdx, points }),
    onMutate: () => {
      setSuggestion('searching')
      return { edit: editRef.current }
    },
    onSuccess: (result, points, context) => {
      // Points placed in the meantime are the user's word and stay.
      // DE: Inzwischen gesetzte Punkte gelten und bleiben.
      if (context.edit !== editRef.current) {
        setSuggestion(null)
        return
      }
      const hinted = Object.keys(points).length > 0
      if (!result.found) {
        setSuggestion(hinted ? 'missingHints' : 'missing')
        if (!hinted) {
          setSelectedName('corner_bl')
        }
        return
      }
      touch(true)
      setPlacedPoints(
        Object.fromEntries(
          Object.entries(result.points).map(([name, [x_px, y_px]]) => [name, { x_px, y_px }]),
        ),
      )
      setSelectedName(null)
      setSuggestion('found')
    },
    onError: (_error, _points, context) => {
      setSuggestion(context?.edit === editRef.current ? 'failed' : null)
    },
  })

  // Nothing saved yet: ask for the first point at once instead of waiting for a click on its name.
  // DE: Noch nichts gespeichert: gleich nach dem ersten Punkt fragen.
  const fresh = saved.isError && notReady(saved.error)
  useEffect(() => {
    if (fresh) {
      setSelectedName((name) => name ?? nextPoint([], null))
    }
  }, [fresh])
  const searched = useRef(false)
  const videoLoaded = Boolean(video.data)
  useEffect(() => {
    if (fresh && videoLoaded && !searched.current) {
      searched.current = true
      searchCourt({})
    }
  }, [fresh, videoLoaded, searchCourt])

  // 404 = not calibrated yet, which is where everybody starts.
  // DE: 404 = noch nicht kalibriert, der normale Anfang.
  const broken = [video, event, teams, anchors, saved].find(
    (query) => query.isError && !(query === saved && notReady(query.error)),
  )
  const otherVideos = (eventVideos.data ?? []).filter((item) => item.id !== videoId)

  const hasUnsaved = pointsDirty || Object.keys(unsaved).length > 0
  const mayLeave = () =>
    hasUnsaved
      ? confirmAction(t('confirm.leaveUnsaved'), t('common.leave'))
      : Promise.resolve(true)
  useLeaveGuard(hasUnsaved, mayLeave)

  function removePoint(name: string) {
    touch(true)
    setSuggestion(null)
    setPlacedPoints((prev) =>
      Object.fromEntries(Object.entries(prev).filter(([key]) => key !== name)),
    )
    setSelectedName(null)
  }

  function placePoint(x_px: number, y_px: number) {
    if (mode === 'players') {
      changeDrafts((prev) => [...prev, newDraft(x_px, y_px)])
      return
    }
    if (!selectedName) {
      return
    }
    touch(true)
    setSuggestion(null)
    const correcting = selectedName in placedPoints
    setPlacedPoints((prev) => ({ ...prev, [selectedName]: { x_px, y_px } }))
    setSelectedName(
      correcting ? null : nextPoint([...Object.keys(placedPoints), selectedName], selectedName),
    )
  }

  return (
    <div>
      <BackButton fallback={`/events/${eventId}`} mayLeave={mayLeave} />
      <h1 className="text-2xl font-bold md:text-3xl">{t('calibration.title')}</h1>

      {broken?.error && (
        <ErrorState error={broken.error} onRetry={() => void broken.refetch()} />
      )}

      <div className="mt-4 grid gap-6 lg:grid-cols-[1fr_260px]">
        <div className="min-w-0">
          {mode === 'court' && suggestion && (
            <CourtSuggestion
              state={suggestion}
              rough={placedNames.length < 6}
              saving={save.isPending}
              onAccept={() => save.mutate()}
              onReject={() => {
                touch(false)
                setSuggestion(null)
                setPlacedPoints({})
                setSelectedName(nextPoint([], null))
              }}
            />
          )}
          {mode === 'court' && suggestion !== 'found' && (
            <CalibrationGuide
              placed={new Set(placedNames)}
              selected={selectedName}
              correcting={selectedName !== null && selectedName in placedPoints}
              onSkip={() => setSelectedName(nextPoint(placedNames, selectedName))}
            />
          )}
          {mode === 'court' &&
            suggestion !== 'searching' &&
            suggestion !== 'found' &&
            (placedNames.length === 0 || (placedNames.length < 6 && canSearchFrom(placedNames))) && (
              <Button variant="outline" className="mb-3" onClick={() => searchCourt(pointsDict)}>
                {t(
                  placedNames.length === 0
                    ? 'calibration.findCourt.start'
                    : 'calibration.findCourt.startHints',
                )}
              </Button>
            )}
          <div className="mb-2 flex items-center gap-3">
            <Label htmlFor="calibration-frame" className="text-muted-foreground">
              {t('calibration.frame')}
            </Label>
            <input
              id="calibration-frame"
              type="range"
              min={0}
              max={lastFrame}
              value={frameIdx}
              onChange={(event) => setFrameIdx(Number(event.target.value))}
              className="min-w-0 flex-1"
            />
            <span className="text-sm tabular-nums">
              {formatClock(frameIdx / (video.data?.fps ?? 25))}
            </span>
          </div>

          <FrameCanvas
            src={`/api/videos/${videoId}/frame?idx=${frameIdx}`}
            placedPoints={placedPoints}
            selectedName={selectedName}
            lines={preview.data?.lines}
            markers={
              mode === 'players'
                ? [
                    ...open.map((player) => ({
                      x_px: player.x_px,
                      y_px: player.y_px,
                      label: player.number === null ? '?' : `${player.number}?`,
                      far: player.side === 'far',
                      suggested: true,
                    })),
                    ...resolved.map((anchor, index) => ({
                      x_px: anchor.x_px,
                      y_px: anchor.y_px,
                      label: anchorLabel(anchor, index),
                      far: anchor.side === 'far',
                    })),
                  ]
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
                    ? 'min-h-11 rounded-md bg-primary px-3 py-1.5 lg:min-h-0 text-sm font-medium text-primary-foreground'
                    : 'min-h-11 rounded-md bg-secondary px-3 py-1.5 lg:min-h-0 text-sm'
                }
              >
                {t(value === 'court' ? 'calibration.modeCourt' : 'calibration.modePlayers')}
              </button>
            ))}
          </div>

          {mode === 'players' && (
            <div className="mt-3 space-y-4">
              {calibrated && (
                <SuggestionsPanel
                  starters={found}
                  open={open}
                  hints={Object.keys(sureHints).length}
                  teams={teams.data ?? []}
                  requesting={findStarters.isPending}
                  choices={choices}
                  onSearch={() => findStarters.mutate(frameIdx)}
                  onAccept={acceptSuggestion}
                  onAcceptAll={acceptAll}
                  onDismiss={(player) =>
                    setDismissed((prev) => [...prev, `${frameIdx}/${player.key}`])
                  }
                />
              )}
              {calibrated ? (
                <AnchorsPanel
                  anchors={resolved}
                  teams={teams.data ?? []}
                  sideTeams={sideTeams}
                  savedFrames={savedFrames}
                  frameIdx={frameIdx}
                  saving={saveAnchors.isPending || deleteAnchors.isPending}
                  hints={hints}
                  choices={choices}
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
                {COURT_POINTS.map((point) => {
                  const placed = point.name in placedPoints
                  const selected = selectedName === point.name
                  const label = t(`calibration.points.${point.name}`)
                  return (
                    <span
                      key={point.name}
                      className={cn(
                        'inline-flex items-center rounded-full border text-sm',
                        placed ? 'bg-primary text-primary-foreground' : 'bg-secondary',
                        selected
                          ? 'border-foreground outline outline-1 outline-foreground'
                          : 'border-transparent',
                      )}
                    >
                      <button
                        type="button"
                        aria-pressed={selected}
                        onClick={() => setSelectedName(selected ? null : point.name)}
                        className={cn('min-h-11 rounded-full py-1 pl-3 lg:min-h-8', !placed && 'pr-3')}
                      >
                        {label}
                      </button>
                      {placed && (
                        <button
                          type="button"
                          aria-label={t('calibration.removePoint', { point: label })}
                          title={t('calibration.removePoint', { point: label })}
                          onClick={() => removePoint(point.name)}
                          className="inline-flex h-11 w-11 items-center justify-center rounded-full lg:h-8 lg:w-8"
                        >
                          <X size={14} aria-hidden />
                        </button>
                      )}
                    </span>
                  )
                })}
              </div>

              {preview.data && (
                <div className="mt-4">
                  <CalibrationAccuracy quality={preview.data} />
                </div>
              )}

              <div className="mt-4 space-y-2">
                {preview.isError && (
                  <span role="alert" className="text-sm text-destructive">
                    {preview.error.message}
                  </span>
                )}
                <div className="flex flex-wrap items-center gap-2">
                  <Label htmlFor="near-side-team">
                    {t('calibration.nearSideTeam')}
                  </Label>
                  <Select
                    id="near-side-team"
                    className="w-44"
                    value={nearSideTeamId}
                    onChange={(event) => {
                      touch(true)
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
                <p className="text-xs text-muted-foreground">{t('calibration.nearSideHint')}</p>
              </div>

              {save.isSuccess && !pointsDirty && (
                <div
                  role="status"
                  className="mt-4 space-y-3 rounded-lg border border-primary bg-card p-4"
                >
                  <p>
                    <span className="font-semibold">{t('calibration.next.title')}</span>{' '}
                    {t('calibration.next.text')}
                  </p>
                  <div className="flex flex-wrap gap-2">
                    <Button onClick={() => navigate(`/events/${eventId}`)}>
                      {t('calibration.next.back')}
                    </Button>
                    <Button variant="outline" onClick={() => setMode('players')}>
                      {t('calibration.next.players')}
                    </Button>
                  </div>
                </div>
              )}

              <div className="mt-4 flex flex-wrap items-center gap-2">
                <Button
                  onClick={() => save.mutate()}
                  disabled={Object.keys(pointsDict).length < 4 || save.isPending}
                >
                  {t('common.save')}
                </Button>
                {pointsDirty && (
                  <span role="status" className="text-sm text-warning">
                    {t('calibration.unsaved')}
                  </span>
                )}
                {otherVideos.length > 0 && (
                  <>
                    <span className="text-sm text-muted-foreground">
                      {t('calibration.copyFrom')}
                    </span>
                    <Select
                      className="w-44"
                      aria-label={t('calibration.copyFrom')}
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

        <div className="mx-auto w-full max-w-xs space-y-3">
          <h2 className="text-lg font-semibold">{t('calibration.court')}</h2>
          <CourtDiagram
            placedNames={new Set(Object.keys(placedPoints))}
            selectedName={selectedName}
            visible={visible}
            players={
              mode === 'players' && courtMap
                ? resolved.map((anchor, index) => ({
                    ...projectPoint(courtMap, anchor.x_px, anchor.y_px),
                    label: anchorLabel(anchor, index),
                    far: anchor.side === 'far',
                  }))
                : undefined
            }
          />
          {visible && (
            <p className="text-sm text-muted-foreground">
              {t(visible.length > 2 ? 'calibration.visibleZone' : 'calibration.nothingVisible')}
            </p>
          )}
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
