import { useSyncExternalStore } from 'react'

import { videosApi, type Video } from '@/lib/api'

export interface Upload {
  name: string
  /** 0–100; at 100 the server is still storing the file. */
  progress: number
  cancel: () => void
}

// Uploads live outside the page: a match takes many minutes, and leaving the event page
// must neither stop it nor hide it when the owner comes back.
// DE: Uploads leben außerhalb der Seite: ein Spiel dauert viele Minuten, und das Verlassen
// der Event-Seite darf ihn weder stoppen noch bei der Rückkehr verstecken.
let uploads: ReadonlyMap<string, Upload> = new Map()
const listeners = new Set<() => void>()

function set(eventId: string, upload: Upload | null) {
  const next = new Map(uploads)
  if (upload) {
    next.set(eventId, upload)
  } else {
    next.delete(eventId)
  }
  uploads = next
  if (uploads.size > 0) {
    window.addEventListener('beforeunload', warnBeforeLeaving)
  } else {
    window.removeEventListener('beforeunload', warnBeforeLeaving)
  }
  listeners.forEach((listener) => listener())
}

/** Closing the tab kills the upload, so the browser asks first. */
function warnBeforeLeaving(event: BeforeUnloadEvent) {
  event.preventDefault()
}

/** Upload a video to an event; null when the owner cancelled it. */
export async function startUpload(eventId: string, file: File): Promise<Video | null> {
  const controller = new AbortController()
  const cancel = () => controller.abort()
  const report = (progress: number) => set(eventId, { name: file.name, progress, cancel })
  report(0)
  try {
    return await videosApi.upload(eventId, file, report, controller.signal)
  } catch (error) {
    if (controller.signal.aborted) {
      return null
    }
    throw error
  } finally {
    set(eventId, null)
  }
}

/** The running upload of an event, if any. */
export function useUpload(eventId: string): Upload | undefined {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => uploads.get(eventId),
  )
}
