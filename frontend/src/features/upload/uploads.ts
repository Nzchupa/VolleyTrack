import { useSyncExternalStore } from 'react'

import { videosApi, type Video } from '@/lib/api'

export interface Upload {
  id: number
  name: string
  /** 0–100, null while it waits for its turn; at 100 the server is still storing the file. */
  progress: number | null
  cancel: () => void
}

// Uploads live outside the page: a match takes many minutes, and leaving the event page
// must neither stop them nor hide them when the owner comes back.
// DE: Uploads leben außerhalb der Seite: ein Spiel dauert viele Minuten, und das Verlassen
// der Event-Seite darf sie weder stoppen noch bei der Rückkehr verstecken.
const NONE: readonly Upload[] = []
const uploads = new Map<string, readonly Upload[]>()
const listeners = new Set<() => void>()
// End of the last upload of each event: the next one waits for it, so the files arrive
// in the order they were chosen and do not share the bandwidth.
// DE: Ende des letzten Uploads je Event: der nächste wartet darauf, damit die Dateien in
// der gewählten Reihenfolge ankommen und sich die Bandbreite nicht teilen.
const lastUpload = new Map<string, Promise<unknown>>()
let counter = 0

function set(eventId: string, list: readonly Upload[]) {
  if (list.length > 0) {
    uploads.set(eventId, list)
  } else {
    uploads.delete(eventId)
  }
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

/** Upload a video to an event after those already running; null when it was cancelled. */
export function startUpload(eventId: string, file: File): Promise<Video | null> {
  const controller = new AbortController()
  const id = (counter += 1)
  const current = () => uploads.get(eventId) ?? NONE
  const remove = () =>
    set(
      eventId,
      current().filter((item) => item.id !== id),
    )
  const aborted = new Promise<void>((resolve) =>
    controller.signal.addEventListener('abort', () => resolve()),
  )
  const cancel = () => {
    controller.abort()
    remove()
  }
  const report = (progress: number) =>
    set(
      eventId,
      current().map((item) => (item.id === id ? { ...item, progress } : item)),
    )
  const before = lastUpload.get(eventId)
  set(eventId, [...current(), { id, name: file.name, progress: before ? null : 0, cancel }])

  const run = async () => {
    if (before) {
      await Promise.race([before, aborted])
      if (controller.signal.aborted) {
        return null
      }
      report(0)
    }
    try {
      return await videosApi.upload(eventId, file, report, controller.signal)
    } catch (error) {
      if (controller.signal.aborted) {
        return null
      }
      throw error
    } finally {
      remove()
    }
  }
  const result = run()
  // A cancelled one is over at once, but those behind it still wait for the ones before it.
  // DE: Ein abgebrochener endet sofort; die dahinter warten trotzdem auf die davor.
  const settled = Promise.allSettled([before, result]).then(() => {
    if (lastUpload.get(eventId) === settled) {
      lastUpload.delete(eventId)
    }
  })
  lastUpload.set(eventId, settled)
  return result
}

/** The running and waiting uploads of an event, in order. */
export function useUploads(eventId: string): readonly Upload[] {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
    () => uploads.get(eventId) ?? NONE,
  )
}
