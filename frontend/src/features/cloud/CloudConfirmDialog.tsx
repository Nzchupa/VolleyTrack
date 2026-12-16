import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { videosApi } from '@/lib/api'

interface CloudConfirmDialogProps {
  videoId: string | null
  onClose: () => void
  onConfirm: (videoId: string) => void
}

/**
 * Shows Modal readiness and a rough time/cost before a cloud run starts (D39).
 * DE: Zeigt Modal-Bereitschaft und grobe Zeit/Kosten vor einem Cloud-Lauf.
 */
export function CloudConfirmDialog({ videoId, onClose, onConfirm }: CloudConfirmDialogProps) {
  const { t } = useTranslation()
  const query = useQuery({
    queryKey: ['cloud-estimate', videoId],
    queryFn: () => videosApi.cloudEstimate(videoId as string),
    enabled: videoId !== null,
  })
  const usd = new Intl.NumberFormat('uk-UA', { style: 'currency', currency: 'USD' })
  const minutes = new Intl.NumberFormat('uk-UA', { maximumFractionDigits: 0 })
  const data = query.data
  const status = data?.status
  const estimate = data?.estimate

  return (
    <Dialog open={videoId !== null} onClose={onClose} title={t('cloud.title')}>
      {query.isLoading && <p className="text-sm text-muted-foreground">{t('common.loading')}</p>}
      {query.isError && <p className="text-sm text-destructive">{query.error.message}</p>}
      {status && !status.ready && (
        <div className="space-y-2 text-sm">
          <p className="text-destructive">{t(`cloud.problem.${status.problem ?? 'token_missing'}`)}</p>
          <p className="text-muted-foreground">{t('cloud.setupHint')}</p>
        </div>
      )}
      {status?.ready && estimate && (
        <div className="space-y-3 text-sm">
          <p className="text-muted-foreground">{t('cloud.what')}</p>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            <dt className="text-muted-foreground">{t('cloud.gpu')}</dt>
            <dd className="tabular-nums">{estimate.gpu}</dd>
            <dt className="text-muted-foreground">{t('cloud.upload')}</dt>
            <dd className="tabular-nums">
              {t('cloud.minutes', { value: minutes.format(Math.max(1, estimate.upload_minutes)) })}
            </dd>
            <dt className="text-muted-foreground">{t('cloud.time')}</dt>
            <dd className="tabular-nums">
              {t('cloud.minutes', { value: minutes.format(Math.max(1, estimate.total_minutes)) })}
            </dd>
            <dt className="text-muted-foreground">{t('cloud.cost')}</dt>
            <dd className="font-semibold tabular-nums">≈ {usd.format(estimate.cost_usd)}</dd>
          </dl>
          <p className="text-xs text-muted-foreground">
            {estimate.measured ? t('cloud.measured') : t('cloud.assumed')}
          </p>
          <p className="text-xs text-muted-foreground">{t('cloud.privacy')}</p>
        </div>
      )}
      <div className="mt-5 flex justify-end gap-2">
        <Button variant="outline" onClick={onClose}>
          {t('common.cancel')}
        </Button>
        <Button
          disabled={!status?.ready || videoId === null}
          onClick={() => videoId && onConfirm(videoId)}
        >
          {t('cloud.start')}
        </Button>
      </div>
    </Dialog>
  )
}
