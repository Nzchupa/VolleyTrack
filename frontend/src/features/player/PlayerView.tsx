import { useEffect, useRef, useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { ActionPanel } from '@/features/actions/ActionPanel'
import { useActionTagging } from '@/features/actions/useActionTagging'
import { NotesPanel } from '@/features/notes/NotesPanel'
import { ScoreBoard } from '@/features/score/ScoreBoard'
import { actionsApi, ralliesApi, videosApi } from '@/lib/api'

import { AssignForm } from './AssignForm'
import { ExportPanel } from './ExportPanel'
import { LineupPanel } from './LineupPanel'
import { Minimap } from './Minimap'
import { SideSwitches } from './SideSwitches'
import { Timeline } from './Timeline'
import { VideoPlayer, type PlayerControls } from './VideoPlayer'

const SETTLE_DELAY_MS = 400

interface PlayerViewProps {
  videoId: string
  /** Time to open the video at. */
  startAt?: number
  onSettle?: (time: number) => void
}

export function PlayerView({ videoId, startAt = 0, onSettle }: PlayerViewProps) {
  const { t } = useTranslation()
  const rootRef = useRef<HTMLDivElement>(null)
  const [currentTime, setCurrentTime] = useState(startAt)
  const [seekTo, setSeekTo] = useState<{ t: number; n: number } | null>(
    startAt > 0 ? { t: startAt, n: 0 } : null,
  )
  const [allPeople, setAllPeople] = useState(false)

  const video = useQuery({ queryKey: ['video', videoId], queryFn: () => videosApi.get(videoId) })
  const fps = video.data?.fps ?? 25
  const durationS = video.data?.duration_s ?? 0
  const rallies = useQuery({
    queryKey: ['rallies', videoId],
    queryFn: () => ralliesApi.list(videoId),
  })
  const actions = useQuery({
    queryKey: ['actions', videoId],
    queryFn: () => actionsApi.list(videoId),
  })
  const playerRef = useRef<PlayerControls>(null)
  const tagging = useActionTagging(videoId, fps, playerRef)
  const { picked } = tagging

  // Late, so that stepping through frames does not flood the address bar; browsers refuse
  // too many changes.
  // DE: Verzögert, damit Einzelbildschritte die Adresse nicht fluten; Browser lehnen zu
  // viele Änderungen ab.
  const settleTimer = useRef<number>()
  useEffect(() => () => window.clearTimeout(settleTimer.current), [])
  function settle(time: number) {
    window.clearTimeout(settleTimer.current)
    settleTimer.current = window.setTimeout(() => onSettle?.(time), SETTLE_DELAY_MS)
  }

  const seek = (time: number) => setSeekTo((prev) => ({ t: time, n: (prev?.n ?? 0) + 1 }))

  // The player opens below the list of videos, often outside the window.
  // DE: Der Player öffnet unter der Videoliste, oft außerhalb des Fensters.
  useEffect(() => {
    rootRef.current?.scrollIntoView?.({ block: 'start', behavior: 'smooth' })
  }, [])

  return (
    <div
      ref={rootRef}
      className="mt-4 grid scroll-mt-4 gap-4 lg:grid-cols-[minmax(0,1fr)_220px]"
    >
      <div className="min-w-0 space-y-2">
        <VideoPlayer
          videoId={videoId}
          fps={fps}
          onTimeChange={setCurrentTime}
          seekTo={seekTo}
          allPeople={allPeople}
          onAllPeopleChange={setAllPeople}
          selectedId={picked?.id}
          onPick={tagging.pick}
          rallies={rallies.data}
          onSettle={settle}
          controls={playerRef}
        />
        {picked ? (
          <AssignForm
            key={picked.id}
            videoId={videoId}
            fps={fps}
            currentTime={currentTime}
            info={picked.info}
            onDone={tagging.assigned}
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            {t('player.pickHint')}{' '}
            <span className="hidden lg:inline">{t('player.keysHint')}</span>
          </p>
        )}
        {video.data && (
          <ActionPanel
            eventId={video.data.event_id}
            videoId={videoId}
            fps={fps}
            currentTime={currentTime}
            rallies={rallies.data ?? []}
            tagging={tagging}
            onSeek={seek}
          />
        )}
        {video.data && (
          <NotesPanel
            eventId={video.data.event_id}
            videoId={videoId}
            fps={fps}
            player={playerRef}
            onSeek={seek}
          />
        )}
        <Timeline
          videoId={videoId}
          fps={fps}
          currentTime={currentTime}
          durationS={durationS}
          switches={video.data?.side_switches ?? undefined}
          actions={actions.data}
          onSeek={seek}
        />
        {video.data && (
          <SideSwitches video={video.data} fps={fps} currentTime={currentTime} onSeek={seek} />
        )}
        <ExportPanel videoId={videoId} fps={fps} currentTime={currentTime} durationS={durationS} />
      </div>
      <div className="min-w-0 space-y-3">
        {video.data && (
          <ScoreBoard
            eventId={video.data.event_id}
            videoId={videoId}
            fps={fps}
            currentTime={currentTime}
          />
        )}
        <Minimap
          videoId={videoId}
          fps={fps}
          currentTime={currentTime}
          allPeople={allPeople}
          picked={picked}
          onPick={tagging.pick}
        />
        <LineupPanel videoId={videoId} fps={fps} currentTime={currentTime} />
      </div>
    </div>
  )
}
