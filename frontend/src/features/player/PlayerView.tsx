import { useEffect, useMemo, useRef, useState } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { ScoreBoard } from '@/features/score/ScoreBoard'
import { ralliesApi, videosApi } from '@/lib/api'

import { AssignForm, type PickedTrack } from './AssignForm'
import { ExportPanel } from './ExportPanel'
import { LineupPanel } from './LineupPanel'
import { Minimap } from './Minimap'
import { SideSwitches } from './SideSwitches'
import { Timeline } from './Timeline'
import { VideoPlayer } from './VideoPlayer'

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
  const [picked, setPicked] = useState<PickedTrack | null>(null)

  const video = useQuery({ queryKey: ['video', videoId], queryFn: () => videosApi.get(videoId) })
  const fps = video.data?.fps ?? 25
  const durationS = video.data?.duration_s ?? 0
  const rallies = useQuery({
    queryKey: ['rallies', videoId],
    queryFn: () => ralliesApi.list(videoId),
  })
  const rallyStarts = useMemo(
    () => (rallies.data ?? []).map((rally) => rally.frame_start / fps).sort((a, b) => a - b),
    [rallies.data, fps],
  )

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
          onPick={setPicked}
          rallyStarts={rallyStarts}
          onSettle={settle}
        />
        {picked ? (
          <AssignForm
            key={picked.id}
            videoId={videoId}
            fps={fps}
            currentTime={currentTime}
            info={picked.info}
            onDone={() => setPicked(null)}
          />
        ) : (
          <p className="text-xs text-muted-foreground">{t('player.pickHint')}</p>
        )}
        <Timeline
          videoId={videoId}
          fps={fps}
          currentTime={currentTime}
          durationS={durationS}
          switches={video.data?.side_switches ?? undefined}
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
          onPick={setPicked}
        />
        <LineupPanel videoId={videoId} fps={fps} currentTime={currentTime} />
      </div>
    </div>
  )
}
