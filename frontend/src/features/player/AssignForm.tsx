import { useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { teamsApi, tracksApi, type TrackDisplay } from '@/lib/api'

import { frameAt } from './overlayFrames'

export interface PickedTrack {
  id: string
  info: TrackDisplay
}

interface AssignFormProps {
  videoId: string
  fps: number
  currentTime: number
  info: TrackDisplay
  /** With the team and number just given, or nothing when closed without. */
  onDone: (assigned?: { teamId: string; number: number }) => void
}

/** Team and number for the player picked on the video or the map. Mount with the track as `key`. */
export function AssignForm({ videoId, fps, currentTime, info, onDone }: AssignFormProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const [chosenTeam, setChosenTeam] = useState<string | null>(null)
  const [number, setNumber] = useState(info.number != null ? String(info.number) : '')
  const [substitution, setSubstitution] = useState(false)
  const teamId =
    chosenTeam ?? info.team_id ?? teams.data?.find((team) => team.is_mine)?.id ?? ''

  const assign = useMutation({
    mutationFn: async () => {
      if (info.identity) {
        const fromFrame = substitution ? frameAt(currentTime, fps) : undefined
        return tracksApi.assignSlot(videoId, info.identity, teamId, Number(number), fromFrame)
      }
      // Not stitched yet (old processing): assign the single track.
      // DE: Noch nicht verbunden (alte Verarbeitung): nur den einen Track zuordnen.
      await tracksApi.assign(videoId, info.track_no!, teamId, Number(number))
      return { op: 'assign', track_nos: [info.track_no!] }
    },
    onSuccess: (result) => {
      toast.success(t('player.assigned', { count: result.track_nos.length }))
      for (const key of ['positions', 'overlay', 'tracks', 'track-edits']) {
        void queryClient.invalidateQueries({ queryKey: [key, videoId] })
      }
      void queryClient.invalidateQueries({ queryKey: ['event-stats'] })
      void queryClient.invalidateQueries({ queryKey: ['players', teamId] })
      onDone({ teamId, number: Number(number) })
    },
    onError: (error) => toast.error(error.message),
  })

  const canAssign =
    (info.identity != null || info.track_no != null) &&
    teamId !== '' &&
    Number(number) > 0 &&
    !assign.isPending

  return (
    <form
      className="space-y-2 rounded-lg border border-border bg-card p-3"
      onSubmit={(event) => {
        event.preventDefault()
        if (canAssign) {
          assign.mutate()
        }
      }}
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="font-medium">{t('player.assignTitle', { label: info.label })}</p>
          <p className="text-xs text-muted-foreground">{t('player.assignHint')}</p>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="shrink-0"
          aria-label={t('common.cancel')}
          onClick={() => onDone()}
        >
          <X size={16} />
        </Button>
      </div>
      {teams.data?.length === 0 ? (
        <p className="text-sm">{t('player.noTeams')}</p>
      ) : (
        <>
          <div className="flex flex-wrap gap-2">
            <Select
              className="min-w-40 flex-1"
              aria-label={t('editor.team')}
              value={teamId}
              onChange={(event) => setChosenTeam(event.target.value)}
            >
              <option value="">{t('editor.team')}</option>
              {teams.data?.map((team) => (
                <option key={team.id} value={team.id}>
                  {team.name}
                </option>
              ))}
            </Select>
            <Input
              className="w-24"
              type="number"
              min={1}
              max={99}
              inputMode="numeric"
              aria-label={t('editor.number')}
              placeholder={t('editor.number')}
              // With a number already there the keys stay free for tagging actions.
              // DE: Ist schon eine Nummer da, bleiben die Tasten für Aktionen frei.
              autoFocus={info.number == null}
              value={number}
              onChange={(event) => setNumber(event.target.value)}
            />
            <Button type="submit" className="flex-1" disabled={!canAssign}>
              {t('editor.assign')}
            </Button>
          </div>
          {info.identity && (
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={substitution}
                onChange={(event) => setSubstitution(event.target.checked)}
              />
              {t('player.substitution')}
            </label>
          )}
        </>
      )}
    </form>
  )
}
