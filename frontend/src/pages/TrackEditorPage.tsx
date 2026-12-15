import { useEffect, useState } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { useParams } from 'react-router-dom'

import { BackButton } from '@/components/BackButton'
import { toast } from 'sonner'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { teamsApi, tracksApi, videosApi } from '@/lib/api'

type Filter = 'all' | 'unassigned' | 'assigned' | 'hidden'

export default function TrackEditorPage() {
  const { eventId, videoId } = useParams<{ eventId: string; videoId: string }>()
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [filter, setFilter] = useState<Filter>('all')
  const [selected, setSelected] = useState<number | null>(null)
  const [teamId, setTeamId] = useState('')
  const [number, setNumber] = useState('')

  const tracks = useQuery({ queryKey: ['tracks', videoId], queryFn: () => tracksApi.list(videoId!) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const video = useQuery({ queryKey: ['video', videoId], queryFn: () => videosApi.get(videoId!) })

  const assign = useMutation({
    mutationFn: () => tracksApi.assign(videoId!, selected!, teamId, Number(number)),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['tracks', videoId] })
      toast.success(t('common.saved'))
      setNumber('')
    },
    onError: (error) => toast.error(error.message),
  })

  const [lastEditId, setLastEditId] = useState<string | null>(null)

  const edit = useMutation({
    mutationFn: (fn: () => Promise<{ id?: string }>) => fn(),
    onSuccess: (result) => {
      if (result?.id) {
        setLastEditId(result.id)
      }
      queryClient.invalidateQueries({ queryKey: ['tracks', videoId] })
    },
    onError: (error) => toast.error(error.message),
  })

  function mergeWithNext() {
    const index = filtered.findIndex((track) => track.track_no === selected)
    const current = filtered[index]
    const next = filtered[index + 1]
    if (current && next) {
      edit.mutate(() => tracksApi.merge(videoId!, [current.track_no, next.track_no]))
    }
  }

  function splitAtMiddle() {
    const track = filtered.find((item) => item.track_no === selected)
    if (track) {
      edit.mutate(() =>
        tracksApi.split(videoId!, track.track_no, Math.round((track.frame_from + track.frame_to) / 2)),
      )
    }
  }

  // Deleted (and referee/merged-away) tracks are hidden; they only show under their own
  // filter so they can be restored. Before, a deleted track looked unchanged.
  const filtered = (tracks.data ?? []).filter((track) => {
    if (filter === 'hidden') return track.hidden
    if (track.hidden) return false
    if (filter === 'unassigned') return track.number == null
    if (filter === 'assigned') return track.number != null
    return true
  })

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (filtered.length === 0) {
        return
      }
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault()
        const index = filtered.findIndex((track) => track.track_no === selected)
        const next =
          event.key === 'ArrowDown'
            ? Math.min(filtered.length - 1, index + 1)
            : Math.max(0, index - 1)
        setSelected(filtered[next].track_no)
      }
      if (event.key === 'Enter' && selected != null && teamId && number) {
        assign.mutate()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [filtered, selected, teamId, number, assign])

  const fps = video.data?.fps ?? 25

  return (
    <div>
      <BackButton fallback={`/events/${eventId}`} />
      <h1 className="text-2xl font-bold md:text-3xl">{t('editor.title')}</h1>

      <div className="mt-4 flex flex-wrap gap-2">
        {(['all', 'unassigned', 'assigned', 'hidden'] as const).map((value) => (
          <button
            key={value}
            type="button"
            onClick={() => setFilter(value)}
            className={
              filter === value
                ? 'rounded-full bg-primary px-3 py-1 text-sm text-primary-foreground'
                : 'rounded-full bg-secondary px-3 py-1 text-sm'
            }
          >
            {t(`editor.filter.${value}`)}
          </button>
        ))}
      </div>

      <div className="mt-4 grid gap-4 lg:grid-cols-[1fr_240px]">
        <div className="space-y-1">
          {filtered.map((track) => (
            <div
              key={track.id}
              onClick={() => setSelected(track.track_no)}
              className={
                selected === track.track_no
                  ? 'flex items-center gap-3 rounded-md border border-primary bg-primary/10 p-2'
                  : 'flex items-center gap-3 rounded-md border border-border bg-card p-2 hover:bg-accent'
              }
            >
              <img
                src={`/api/tracks/${track.id}/thumb`}
                alt=""
                className="h-12 w-16 shrink-0 rounded object-cover"
              />
              <span className="w-12 font-medium tabular-nums">#{track.track_no}</span>
              <span className="flex-1 text-sm text-muted-foreground tabular-nums">
                {((track.frame_to - track.frame_from) / fps).toFixed(1)} с
              </span>
              {track.hidden && <Badge variant="destructive">{t('editor.hiddenBadge')}</Badge>}
              {track.number != null ? (
                <Badge>№{track.number}</Badge>
              ) : (
                <Badge variant="muted">{t('editor.unassigned')}</Badge>
              )}
            </div>
          ))}
        </div>

        <div className="space-y-3">
          <div className="space-y-2">
            <Label>{t('editor.team')}</Label>
            <Select value={teamId} onChange={(event) => setTeamId(event.target.value)}>
              <option value="">—</option>
              {teams.data?.map((team) => (
                <option key={team.id} value={team.id}>
                  {team.name}
                </option>
              ))}
            </Select>
          </div>
          <div className="space-y-2">
            <Label>{t('editor.number')}</Label>
            <Input
              type="number"
              min={1}
              value={number}
              onChange={(event) => setNumber(event.target.value)}
            />
          </div>
          <Button
            className="w-full"
            disabled={selected == null || !teamId || !number || assign.isPending}
            onClick={() => assign.mutate()}
          >
            {t('editor.assign')}
          </Button>

          <div className="grid grid-cols-2 gap-2">
            <Button
              variant="outline"
              disabled={selected == null}
              onClick={() => edit.mutate(() => tracksApi.delete(videoId!, selected!))}
            >
              {t('editor.delete')}
            </Button>
            <Button
              variant="outline"
              disabled={selected == null}
              onClick={() => edit.mutate(() => tracksApi.restore(videoId!, selected!))}
            >
              {t('editor.restore')}
            </Button>
            <Button variant="outline" disabled={selected == null} onClick={mergeWithNext}>
              {t('editor.merge')}
            </Button>
            <Button variant="outline" disabled={selected == null} onClick={splitAtMiddle}>
              {t('editor.split')}
            </Button>
            <Button
              variant="outline"
              className="col-span-2"
              disabled={!lastEditId}
              onClick={() => edit.mutate(() => tracksApi.undo(lastEditId!))}
            >
              {t('editor.undo')}
            </Button>
          </div>
        </div>
      </div>
    </div>
  )
}
