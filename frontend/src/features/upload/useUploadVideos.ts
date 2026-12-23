import { useCallback } from 'react'

import { useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { startUpload } from './uploads'

// Browsers leave the type empty for some containers (MKV, MTS), so only what is clearly
// something else is refused here; the server checks the file itself.
// DE: Für manche Container (MKV, MTS) bleibt der Typ leer; abgelehnt wird hier nur, was klar
// etwas anderes ist, der Server prüft die Datei selbst.
const mayBeVideo = (file: File) => file.type === '' || file.type.startsWith('video/')

/** Upload files to an event one after another; goes on when the page is left. */
export function useUploadVideos() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  return useCallback(
    (eventId: string, files: Iterable<File>) => {
      const all = [...files]
      const videos = all.filter(mayBeVideo)
      if (videos.length < all.length) {
        toast.error(t('event.notVideo'))
      }
      // Cameras number the parts of a match: GX010012, GX010013, …
      // DE: Kameras nummerieren die Teile eines Spiels.
      videos.sort((a, b) => a.name.localeCompare(b.name, 'uk', { numeric: true }))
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
