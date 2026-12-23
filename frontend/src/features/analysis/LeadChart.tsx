import { useTranslation } from 'react-i18next'
import {
  Bar,
  BarChart,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { TOOLTIP_STYLE } from '@/lib/charts'

import type { LeadStep } from './summary'

interface LeadChartProps {
  steps: LeadStep[]
  teams: [string, string]
  colors: [string, string]
  /** Highest lead over all sets, so that sets shown side by side can be compared. */
  limit: number
  onWatch: (videoId: string, time: number) => void
}

/** Who was ahead after every rally of a set: team A upwards, team B downwards. */
export function LeadChart({ steps, teams, colors, limit, onWatch }: LeadChartProps) {
  const { t } = useTranslation()
  const data = steps.map((step, index) => ({ ...step, no: index + 1 }))
  const side = (name: string, color: string) => (
    <p className="flex items-center gap-2 text-xs text-muted-foreground">
      <span aria-hidden className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
      {t('overview.ahead', { team: name })}
    </p>
  )
  return (
    <div>
      {side(teams[0], colors[0])}
      <ResponsiveContainer width="100%" height={150}>
        <BarChart data={data} margin={{ top: 4, right: 0, bottom: 4, left: 0 }} barCategoryGap={1}>
          <XAxis dataKey="no" hide />
          <YAxis
            width={24}
            domain={[-limit, limit]}
            ticks={[-limit, 0, limit]}
            tickFormatter={(value: number) => String(Math.abs(value))}
            stroke="var(--text-muted)"
            tickLine={false}
            axisLine={false}
            fontSize={12}
          />
          <Tooltip
            {...TOOLTIP_STYLE}
            formatter={(_value, _name, item) => {
              const { points } = item.payload as LeadStep
              return [`${points[0]}:${points[1]}`, t('rallies.score')]
            }}
            labelFormatter={(no) => t('overview.afterRally', { no })}
          />
          <ReferenceLine y={0} stroke="var(--control-border)" />
          <Bar
            dataKey="lead"
            maxBarSize={20}
            radius={[3, 3, 0, 0]}
            isAnimationActive={false}
            className="cursor-pointer"
            onClick={(_bar, index) => {
              const { rally } = steps[index]
              onWatch(rally.video_id, rally.frame_start / rally.fps)
            }}
          >
            {data.map((step) => (
              <Cell key={step.no} fill={colors[step.lead > 0 ? 0 : 1]} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
      {side(teams[1], colors[1])}
    </div>
  )
}
