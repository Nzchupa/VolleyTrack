import { useRef } from 'react'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, RotateCcw, Save, Trash2, Upload } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { confirmAction } from '@/components/confirm'
import { ErrorState } from '@/components/ErrorState'
import { Button, buttonVariants } from '@/components/ui/button'
import { type Backup, backupsApi } from '@/lib/api'
import { formatBytes, formatDateTime } from '@/lib/format'

/** Settings section: make a backup, go back to one, keep it as a file (SPEC §5.13). */
export function BackupsPanel() {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const fileRef = useRef<HTMLInputElement>(null)
  const backups = useQuery({ queryKey: ['backups'], queryFn: backupsApi.list })

  const refresh = () => queryClient.invalidateQueries({ queryKey: ['backups'] })
  const onError = (error: Error) => {
    toast.error(error.message)
    // The list may be out of date, e.g. the backup was deleted in another tab.
    void refresh()
  }

  const create = useMutation({
    mutationFn: backupsApi.create,
    onSuccess: () => {
      toast.success(t('backups.created'))
      void refresh()
    },
    onError,
  })
  const add = useMutation({
    mutationFn: backupsApi.upload,
    onSuccess: () => {
      toast.success(t('backups.added'))
      void refresh()
    },
    onError,
  })
  const restore = useMutation({
    mutationFn: backupsApi.restore,
    onSuccess: () => {
      toast.success(t('backups.restored'))
      // Everything the pages remember belongs to the state before the restore.
      // DE: Alles Zwischengespeicherte gehört zum Stand vor der Wiederherstellung.
      void queryClient.resetQueries()
    },
    onError,
  })
  const remove = useMutation({
    mutationFn: backupsApi.remove,
    onSuccess: () => {
      toast.success(t('common.deleted'))
      void refresh()
    },
    onError,
  })
  const busy = create.isPending || add.isPending || restore.isPending || remove.isPending

  async function askRestore(backup: Backup) {
    const text = t('backups.confirmRestore', { date: formatDateTime(backup.created_at) })
    if (await confirmAction(text, t('backups.restore'))) restore.mutate(backup.id)
  }

  async function askRemove(backup: Backup) {
    const text = t('backups.confirmRemove', { date: formatDateTime(backup.created_at) })
    if (await confirmAction(text, t('common.delete'))) remove.mutate(backup.id)
  }

  return (
    <section className="mt-8" aria-labelledby="backups-title">
      <h2 id="backups-title" className="text-lg font-semibold">
        {t('backups.title')}
      </h2>
      <p className="mt-2 max-w-prose text-sm text-muted-foreground">{t('backups.hint')}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button onClick={() => create.mutate()} disabled={busy}>
          <Save size={16} aria-hidden />
          {create.isPending ? t('backups.creating') : t('backups.create')}
        </Button>
        <Button variant="outline" onClick={() => fileRef.current?.click()} disabled={busy}>
          <Upload size={16} aria-hidden />
          {add.isPending ? t('backups.adding') : t('backups.addFile')}
        </Button>
        <input
          ref={fileRef}
          type="file"
          accept=".zip,application/zip"
          className="hidden"
          aria-label={t('backups.addFile')}
          onChange={(change) => {
            const file = change.target.files?.[0]
            if (file) add.mutate(file)
            change.target.value = ''
          }}
        />
      </div>

      {backups.isError && (
        <ErrorState error={backups.error} onRetry={() => void backups.refetch()} />
      )}
      {backups.data?.length === 0 && (
        <p className="mt-3 text-sm text-muted-foreground">{t('backups.empty')}</p>
      )}
      <ul className="mt-3 space-y-2">
        {backups.data?.map((backup) => {
          const date = formatDateTime(backup.created_at)
          return (
            <li
              key={backup.id}
              className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-border bg-card p-3 text-sm"
            >
              <div className="min-w-0 flex-1 basis-60">
                <p className="font-medium tabular-nums">{date}</p>
                {backup.reason === 'before_restore' && <p>{t('backups.beforeRestore')}</p>}
                <p className="tabular-nums text-muted-foreground">
                  {t('backups.contents', {
                    events: backup.events,
                    videos: backup.videos,
                    teams: backup.teams,
                    size: formatBytes(backup.size_bytes),
                  })}
                </p>
              </div>
              <div className="flex gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => void askRestore(backup)}
                >
                  <RotateCcw size={16} aria-hidden />
                  {restore.isPending && restore.variables === backup.id
                    ? t('backups.restoring')
                    : t('backups.restore')}
                </Button>
                <a
                  href={backupsApi.downloadUrl(backup.id)}
                  download
                  title={t('backups.download', { date })}
                  aria-label={t('backups.download', { date })}
                  className={buttonVariants({ variant: 'ghost', size: 'icon' })}
                >
                  <Download size={16} aria-hidden />
                </a>
                <Button
                  variant="ghost"
                  size="icon"
                  disabled={busy}
                  title={t('backups.remove', { date })}
                  aria-label={t('backups.remove', { date })}
                  onClick={() => void askRemove(backup)}
                >
                  <Trash2 size={16} aria-hidden />
                </Button>
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
