import { useCallback } from 'react'

import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { confirmAction } from '@/components/confirm'
import { storageApi } from '@/lib/api'
import { formatBytes } from '@/lib/format'

import { startUpload } from './uploads'

// Browsers leave the type empty for some containers (MKV, MTS), so only what is clearly
// something else is refused here; the server checks the file itself.
// DE: Für manche Container (MKV, MTS) bleibt der Typ leer; abgelehnt wird hier nur, was klar
// etwas anderes ist, der Server prüft die Datei selbst.
const mayBeVideo = (file: File) => file.type === '' || file.type.startsWith('video/')

/**
 * Space the upload takes: every file, the copy for processing (half of it at most in the
 * videos measured) and the largest file once more while it is being received.
 * DE: Platzbedarf: jede Datei, die Kopie für die Verarbeitung (gemessen höchstens die Hälfte)
 * und die größte Datei ein zweites Mal, während sie empfangen wird.
 */
function spaceNeeded(files: File[]): number {
  const sizes = files.map((file) => file.size)
  return 1.5 * sizes.reduce((sum, size) => sum + size, 0) + Math.max(...sizes)
}

/** Upload files to an event one after another; goes on when the page is left. */
export function useUploadVideos() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  return useCallback(
    async (eventId: string, files: Iterable<File>) => {
      const all = [...files]
      const videos = all.filter(mayBeVideo)
      if (videos.length < all.length) {
        toast.error(t('event.notVideo'))
      }
      // Cameras number the parts of a match: GX010012, GX010013, …
      // DE: Kameras nummerieren die Teile eines Spiels.
      videos.sort((a, b) => a.name.localeCompare(b.name, 'uk', { numeric: true }))
      if (videos.length === 0) return
      // Without an answer the upload goes on: it has its own error for a full disk.
      // DE: Ohne Antwort geht es weiter: der Upload meldet eine volle Platte selbst.
      const disk = await storageApi.disk().catch(() => null)
      if (disk && disk.free_bytes < spaceNeeded(videos) + disk.reserve_bytes) {
        const question = t('event.uploadNoSpace', {
          free: formatBytes(disk.free_bytes),
          needed: formatBytes(spaceNeeded(videos) + disk.reserve_bytes),
        })
        if (!(await confirmAction(question, t('event.uploadAnyway')))) return
      }
      for (const file of videos) {
        startUpload(eventId, file).then(
          (video) => {
            if (!video) {
              toast.info(t('event.uploadCancelled'))
              return
            }
            for (const key of [['videos', eventId], ['jobs'], ['events']]) {
              void queryClient.invalidateQueries({ queryKey: key })
            }
            toast.success(t('event.uploaded', { name: file.name }))
          },
          (error: Error) => toast.error(`${file.name}: ${error.message}`),
        )
      }
    },
    [queryClient, t],
  )
}
