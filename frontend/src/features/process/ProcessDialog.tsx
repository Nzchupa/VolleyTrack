import { useEffect, useRef, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { TriangleAlert } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { toast } from 'sonner'

import { ErrorState } from '@/components/ErrorState'
import { Button, buttonVariants } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { Select } from '@/components/ui/select'
import {
  processingApi,
  type Event,
  type PreflightVideo,
  type PreflightWarning,
  type Team,
  type Video,
} from '@/lib/api'
import { formatBytes, formatClock, formatNumber } from '@/lib/format'

import { enoughSpace, preselected, startsByItself } from './plan'

interface ProcessDialogProps {
  event: Event
  teams: Team[]
  videos: Video[]
  /** Only this video; all of the event without it. */
  videoId?: string
  preset: string
  onClose: () => void
}

/**
 * Checks the videos first and then starts them one after another. Without anything to tell
 * or decide it starts by itself.
 * DE: Prüft erst die Videos und startet sie dann nacheinander; ohne Befund von selbst.
 */
export function ProcessDialog({ event, teams, videos, videoId, preset, onClose }: ProcessDialogProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  // What the owner changed; everything else follows the check.
  // DE: Was der Besitzer geändert hat; alles andere folgt der Prüfung.
  const [ticked, setTicked] = useState<Record<string, boolean>>({})
  const [nearTeams, setNearTeams] = useState<Record<string, string>>({})

  // A file that has just finished preparing is checked again by itself.
  // DE: Eine gerade fertig vorbereitete Datei wird von selbst erneut geprüft.
  const state = videos.map((video) => `${video.id}:${video.status}`).join()
  const check = useQuery({
    queryKey: ['preflight', event.id, videoId ?? null, state],
    queryFn: () => processingApi.check(event.id, videoId),
    placeholderData: (previous) => previous,
    staleTime: Infinity, // looking away and back must not read the files again
    gcTime: 0,
  })

  const start = useMutation({
    mutationFn: (chosen: PreflightVideo[]) =>
      processingApi.start(
        event.id,
        preset,
        chosen.map(({ video_id, calibration }) => ({
          video_id,
          calibration: calibration && {
            video_id: calibration.video_id,
            frame_idx: calibration.frame_idx,
            near_side_team_id: (nearTeams[video_id] ?? calibration.near_side_team_id) || null,
          },
        })),
      ),
    onSuccess: ({ queued }) => {
      for (const key of ['jobs', 'videos', 'calibration']) {
        void queryClient.invalidateQueries({ queryKey: [key] })
      }
      toast.success(queued > 1 ? t('process.queued', { count: queued }) : t('event.processQueued'))
      onClose()
    },
  })

  const data = check.data
  const first = useRef(true)
  const { mutate } = start
  useEffect(() => {
    if (!data || !first.current) return
    first.current = false
    if (startsByItself(data)) {
      mutate(preselected(data))
    }
  }, [data, mutate])

  const defaults = new Set(data ? preselected(data).map((video) => video.video_id) : [])
  const chosen = (data?.videos ?? []).filter(
    (video) => video.reason === null && (ticked[video.video_id] ?? defaults.has(video.video_id)),
  )
  const eventTeams = teams.filter((team) => [event.team_a_id, event.team_b_id].includes(team.id))

  function warningText(warning: PreflightWarning): string {
    return t(`process.warning.${warning.code}`, {
      percent: formatNumber((warning.share ?? 0) * 100),
      time: formatClock(warning.at_s ?? 0),
      error: formatNumber(warning.error_cm ?? 0),
    })
  }

  function row(video: PreflightVideo) {
    const source = video.calibration
    return (
      <li key={video.video_id} className="space-y-2 rounded-lg border border-border p-3">
        <label className="flex min-h-6 items-start gap-3 text-sm font-medium">
          <input
            type="checkbox"
            className="mt-0.5 size-4 shrink-0"
            disabled={video.reason !== null || start.isPending}
            checked={chosen.includes(video)}
            onChange={(change) =>
              setTicked((all) => ({ ...all, [video.video_id]: change.target.checked }))
            }
          />
          <span className="min-w-0 break-words">
            {video.name}
            {video.processed && (
              <span className="font-normal text-muted-foreground"> · {t('process.hasResults')}</span>
            )}
          </span>
        </label>
        {video.reason && (
          <div className="flex flex-wrap items-center gap-2 pl-7 text-sm text-muted-foreground">
            <span className="min-w-0 flex-1 basis-48">{t(`process.reason.${video.reason}`)}</span>
            {(video.reason === 'not_calibrated' || video.reason === 'other_view') && (
              <Link
                to={`/events/${event.id}/videos/${video.video_id}/calibrate`}
                className={buttonVariants({ size: 'sm', variant: 'outline' })}
              >
                {t('event.calibrate')}
              </Link>
            )}
          </div>
        )}
        {source && (
          <div className="space-y-2 pl-7 text-sm">
            <p className="text-muted-foreground">
              {t('process.copied', { name: source.video_name })}
            </p>
            {eventTeams.length === 2 && (
              <label className="flex flex-wrap items-center gap-2">
                <span>{t('calibration.nearSideTeam')}</span>
                <Select
                  className="w-44 min-w-0"
                  value={nearTeams[video.video_id] ?? source.near_side_team_id ?? ''}
                  onChange={(change) =>
                    setNearTeams((all) => ({ ...all, [video.video_id]: change.target.value }))
                  }
                >
                  {!source.near_side_team_id && <option value="">—</option>}
                  {eventTeams.map((team) => (
                    <option key={team.id} value={team.id}>
                      {team.name}
                    </option>
                  ))}
                </Select>
              </label>
            )}
          </div>
        )}
        {video.warnings
          // Answered right here by choosing the team (DE: hier durch die Teamwahl beantwortet).
          .filter(({ code }) => code !== 'no_near_team' || !nearTeams[video.video_id])
          .map((warning) => (
            <Warning key={warning.code} text={warningText(warning)} />
          ))}
      </li>
    )
  }

  const checking = check.isPending || (start.isPending && !!data && startsByItself(data))
  return (
    <Dialog
      open
      onClose={onClose}
      title={t(videoId ? 'process.titleOne' : 'process.titleAll')}
      className="max-w-xl"
    >
      {check.isError ? (
        <ErrorState error={check.error} onRetry={() => void check.refetch()} />
      ) : checking || !data ? (
        <p role="status" className="text-sm text-muted-foreground">
          {t('process.checking')}
        </p>
      ) : (
        <div className="space-y-3">
          {!enoughSpace(data, chosen) && (
            <Warning
              text={t(data.disk.drive ? 'process.diskWindows' : 'process.disk', {
                free: formatBytes(data.disk.free_bytes),
                drive: data.disk.drive,
              })}
            />
          )}
          {data.teams_missing && <Warning text={t('process.teamsMissing')} />}
          <ul className="space-y-2">{data.videos.map(row)}</ul>
          {data.videos.some((video) => video.calibration) && (
            <p className="text-xs text-muted-foreground">{t('process.sidesHint')}</p>
          )}
          {data.videos.length > 1 && (
            <p className="text-xs text-muted-foreground">{t('process.orderHint')}</p>
          )}
        </div>
      )}
      {start.isError && (
        <p role="alert" className="mt-3 text-sm text-destructive">
          {start.error.message}
        </p>
      )}
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <Button variant="outline" onClick={onClose}>
          {t('common.cancel')}
        </Button>
        {data && !checking && !check.isError && (
          <Button
            disabled={chosen.length === 0 || start.isPending}
            onClick={() => start.mutate(chosen)}
          >
            {data.videos.length > 1
              ? t('process.start', { count: chosen.length })
              : t('event.process')}
          </Button>
        )}
      </div>
    </Dialog>
  )
}

function Warning({ text }: { text: string }) {
  return (
    <p className="flex items-start gap-2 text-sm">
      <TriangleAlert size={18} className="shrink-0 text-warning" aria-hidden />
      <span className="min-w-0">{text}</span>
    </p>
  )
}
