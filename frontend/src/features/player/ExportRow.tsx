import { Download, Trash2, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button, buttonVariants } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { exportsApi, type VideoExport } from '@/lib/api'
import { formatBytes } from '@/lib/format'

/** A video being made or ready to download. */
export function ExportRow({
  item,
  title,
  onCancel,
  onRemove,
}: {
  item: Pick<VideoExport, 'id' | 'status' | 'progress' | 'error' | 'size_bytes'>
  title: string
  onCancel: () => void
  onRemove: () => void
}) {
  const { t } = useTranslation()
  const active = item.status === 'queued' || item.status === 'running'
  return (
    <li className="rounded-md border border-border p-2 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">
          {title}
        </span>
        <span className="text-muted-foreground">{t(`job.status.${item.status}`, item.status)}</span>
        <div className="ml-auto flex gap-1">
          {item.status === 'done' && (
            <a
              href={exportsApi.downloadUrl(item.id)}
              download
              className={buttonVariants({ variant: 'outline', size: 'sm' })}
            >
              <Download size={16} className="mr-1" />
              {t('export.download')}
              {item.size_bytes != null &&
                ` (${formatBytes(item.size_bytes)})`}
            </a>
          )}
          {active ? (
            <Button variant="outline" size="sm" onClick={onCancel} aria-label={t('job.cancel')}>
              <X size={16} />
            </Button>
          ) : (
            <Button variant="outline" size="sm" onClick={onRemove} aria-label={t('export.remove')}>
              <Trash2 size={16} />
            </Button>
          )}
        </div>
      </div>
      {active && <Progress value={item.progress * 100} className="mt-2" />}
      {item.status === 'failed' && item.error && (
        <p className="mt-1 text-destructive">{item.error}</p>
      )}
    </li>
  )
}
