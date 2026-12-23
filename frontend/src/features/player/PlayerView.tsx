import { useState } from 'react'

import { useQuery } from '@tanstack/react-query'

import { ScoreBoard } from '@/features/score/ScoreBoard'
import { videosApi } from '@/lib/api'
import { ExportPanel } from './ExportPanel'
import { LineupPanel } from './LineupPanel'
import { Minimap } from './Minimap'
import { Timeline } from './Timeline'
import { VideoPlayer } from './VideoPlayer'

export function PlayerView({ videoId }: { videoId: string }) {
  const [currentTime, setCurrentTime] = useState(0)
  const [seekTo, setSeekTo] = useState<{ t: number; n: number } | null>(null)
  const [allPeople, setAllPeople] = useState(false)

  const video = useQuery({ queryKey: ['video', videoId], queryFn: () => videosApi.get(videoId) })
  const fps = video.data?.fps ?? 25
  const durationS = video.data?.duration_s ?? 0

  return (
    <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_220px]">
      <div className="min-w-0 space-y-2">
        <VideoPlayer
          videoId={videoId}
          fps={fps}
          onTimeChange={setCurrentTime}
          seekTo={seekTo}
          allPeople={allPeople}
          onAllPeopleChange={setAllPeople}
        />
        <Timeline
          videoId={videoId}
          fps={fps}
          currentTime={currentTime}
          durationS={durationS}
          onSeek={(time) => setSeekTo((prev) => ({ t: time, n: (prev?.n ?? 0) + 1 }))}
        />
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
        <Minimap videoId={videoId} fps={fps} currentTime={currentTime} allPeople={allPeople} />
        <LineupPanel videoId={videoId} fps={fps} currentTime={currentTime} />
      </div>
    </div>
  )
}
