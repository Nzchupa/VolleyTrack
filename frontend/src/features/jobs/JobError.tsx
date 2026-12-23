import { useTranslation } from 'react-i18next'

import type { Job } from '@/lib/api'

import { jobErrorText } from './jobError'

/** What went wrong in words, with the raw message folded away for a bug report. */
export function JobError({ job }: { job: Job }) {
  const { t } = useTranslation()
  if (!job.error) return null
  const text = jobErrorText(t, job.error, job.kind)
  return (
    <div className="mt-1 text-sm break-words text-destructive">
      <p>{text}</p>
      {text !== job.error && (
        <details className="mt-1 text-xs text-muted-foreground">
          <summary className="cursor-pointer">{t('job.errorDetails')}</summary>
          <p className="mt-1 font-mono break-all">{job.error}</p>
        </details>
      )}
    </div>
  )
}
