import { useRef, useState, type RefObject } from 'react'

import { useMutation, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import type { PickedTrack } from '@/features/player/AssignForm'
import { frameAt } from '@/features/player/overlayFrames'
import type { PlayerControls } from '@/features/player/VideoPlayer'
import { actionsApi, type ActionKind, type ActionTag, type NewAction } from '@/lib/api'

/** An action whose player is still to be named. */
export interface PendingAction {
  kind: ActionKind
  frame: number
}

/**
 * Tagging works both ways round: key, then player (the video waits meanwhile), or player,
 * then key. If the video ran before, it goes on after the tag.
 * DE: Markieren geht in beide Richtungen: Taste, dann Spieler (das Video wartet), oder
 * Spieler, dann Taste. Lief das Video vorher, läuft es danach weiter.
 */
export function useActionTagging(videoId: string, fps: number, player: RefObject<PlayerControls>) {
  const queryClient = useQueryClient()
  const [picked, setPicked] = useState<PickedTrack | null>(null)
  const [pending, setPending] = useState<PendingAction | null>(null)
  const [saved, setSaved] = useState<ActionTag | null>(null)
  const resumeRef = useRef(false)

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['actions', videoId] })
    void queryClient.invalidateQueries({ queryKey: ['event-actions'] })
    // Tags name servers and players on the court (DE: Markierungen nennen Aufschläger und Spieler).
    void queryClient.invalidateQueries({ queryKey: ['event-stats'] })
    void queryClient.invalidateQueries({ queryKey: ['event-shots'] })
    void queryClient.invalidateQueries({ queryKey: ['event-defence'] })
    void queryClient.invalidateQueries({ queryKey: ['highlights'] })
    void queryClient.invalidateQueries({ queryKey: ['review'] })
  }
  const create = useMutation({
    mutationFn: (tag: NewAction) => actionsApi.create(videoId, tag),
    onSuccess: (tag) => {
      setSaved(tag)
      refresh()
    },
    onError: (error) => toast.error(error.message),
  })
  const remove = useMutation({
    mutationFn: (id: string) => actionsApi.remove(id),
    onSuccess: (_, id) => {
      setSaved((tag) => (tag?.id === id ? null : tag))
      refresh()
    },
    onError: (error) => toast.error(error.message),
  })

  function copy(tag: ActionTag, kind: ActionKind) {
    const { frame_idx, team_id, number } = tag
    create.mutate({ frame_idx, kind, team_id, number })
  }

  function finish() {
    setPending(null)
    setPicked(null)
    if (resumeRef.current) {
      player.current?.play()
    }
    resumeRef.current = false
  }

  function save(action: PendingAction, teamId: string, number: number | null) {
    create.mutate({ frame_idx: action.frame, kind: action.kind, team_id: teamId, number })
    finish()
  }

  /** A key or button for an action. */
  function start(kind: ActionKind) {
    if (pending) {
      // Another key corrects the first one; the moment stays.
      // DE: Eine andere Taste korrigiert die erste; der Moment bleibt.
      setPending({ ...pending, kind })
      return
    }
    const action = { kind, frame: frameAt(player.current?.time() ?? 0, fps) }
    if (picked?.info.team_id && picked.info.number != null) {
      save(action, picked.info.team_id, picked.info.number)
      return
    }
    if (player.current?.playing()) {
      resumeRef.current = true
      player.current.pause()
    } else if (!picked) {
      resumeRef.current = false
    }
    setPending(action)
  }

  /** A click on the video or the map; true = the click is used up. */
  function pick(track: PickedTrack | null, wasPlaying = false): boolean {
    if (pending) {
      if (track?.info.team_id && track.info.number != null) {
        save(pending, track.info.team_id, track.info.number)
      } else {
        setPicked(track)
      }
      return true
    }
    resumeRef.current = wasPlaying && track !== null
    setPicked(track)
    return false
  }

  return {
    picked,
    pick,
    pending,
    start,
    /** Names the player of the pending action. */
    choose: (teamId: string, number: number | null) => pending && save(pending, teamId, number),
    cancel: finish,
    /** The number form is done; a pending action takes the number just given. */
    assigned: (player?: { teamId: string; number: number }) => {
      if (pending && player) {
        save(pending, player.teamId, player.number)
      } else {
        setPicked(null)
      }
    },
    saved,
    /** An action found by the program is right: keep it as the owner's word. */
    confirm: (tag: ActionTag) => copy(tag, tag.kind),
    /** Takes a tag away, or says that the program saw an action that was none. */
    remove: (tag: ActionTag) => (tag.source === 'auto' ? copy(tag, 'none') : remove.mutate(tag.id)),
    removing: remove.isPending || create.isPending,
  }
}

export type ActionTagging = ReturnType<typeof useActionTagging>
