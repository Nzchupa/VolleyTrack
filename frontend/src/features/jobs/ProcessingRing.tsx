import { useTranslation } from 'react-i18next'

import type { Job } from '@/lib/api'
import { cn } from '@/lib/utils'

import { jobErrorText } from './jobError'
import { latestByStage, overallProgress, STAGES } from './stages'

const SIZE = 44
const STROKE = 5
const RADIUS = (SIZE - STROKE) / 2
const CIRCUMFERENCE = 2 * Math.PI * RADIUS
const GAP = 3 // px of circumference between stage segments

function segmentClass(job: Job | undefined): string {
  if (!job) return 'text-muted'
  if (job.status === 'failed') return 'text-destructive'
  if (job.status === 'done' || job.status === 'running') return 'text-primary'
  return 'text-muted'
}

/**
 * Small ring with one segment per processing stage (proxy → detect → track →
 * postprocess → stats). Done stages are full, the running one fills with its progress.
 */
export function ProcessingRing({ jobs }: { jobs: Job[] }) {
  const { t } = useTranslation()
  const byStage = latestByStage(jobs)
  const current =
    STAGES.map((stage) => byStage[stage]).find(
      (job) => job && (job.status === 'running' || job.status === 'failed'),
    ) ?? STAGES.map((stage) => byStage[stage]).find((job) => job?.status === 'queued')
  const pct = Math.round(overallProgress(byStage) * 100)
  const segment = CIRCUMFERENCE / STAGES.length

  const label = current
    ? `${t(`job.kind.${current.kind}`, current.kind)} · ${t(`job.status.${current.status}`, current.status)}`
    : t('job.allDone')

  return (
    <div className="flex items-center gap-2" title={current?.error ? `${label}: ${jobErrorText(t, current.error, current.kind)}` : label} aria-label={`${label}, ${pct}%`}>
      <svg width={SIZE} height={SIZE} viewBox={`0 0 ${SIZE} ${SIZE}`} className="-rotate-90">
        {STAGES.map((stage, index) => {
          const job = byStage[stage]
          const skipped = !job && STAGES.slice(index + 1).some((later) => byStage[later])
          const fill =
            job?.status === 'running'
              ? Math.max(0.05, job.progress)
              : job?.status === 'done' || skipped
                ? 1
                : 0
          const offset = -index * segment
          return (
            <g key={stage}>
              {/* Track of the segment. */}
              <circle
                cx={SIZE / 2}
                cy={SIZE / 2}
                r={RADIUS}
                fill="none"
                stroke="currentColor"
                strokeWidth={STROKE}
                className={job?.status === 'failed' ? 'text-destructive' : 'text-muted'}
                strokeDasharray={`${segment - GAP} ${CIRCUMFERENCE}`}
                strokeDashoffset={offset}
              />
              {fill > 0 && (
                <circle
                  cx={SIZE / 2}
                  cy={SIZE / 2}
                  r={RADIUS}
                  fill="none"
                  stroke="currentColor"
                  strokeWidth={STROKE}
                  className={cn(skipped ? 'text-primary' : segmentClass(job), 'transition-all')}
                  strokeDasharray={`${(segment - GAP) * fill} ${CIRCUMFERENCE}`}
                  strokeDashoffset={offset}
                  data-stage={stage}
                />
              )}
            </g>
          )
        })}
        <text
          x="50%"
          y="50%"
          dominantBaseline="central"
          textAnchor="middle"
          className="rotate-90 fill-foreground text-[10px] font-semibold"
          style={{ transformOrigin: 'center' }}
        >
          {pct}%
        </text>
      </svg>
      <span className="hidden text-xs text-muted-foreground sm:inline">{label}</span>
    </div>
  )
}
