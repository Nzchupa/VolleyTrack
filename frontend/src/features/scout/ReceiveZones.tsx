import { useTranslation } from 'react-i18next'

import { CourtDiagram } from '@/features/actions/CourtDiagram'
import type { Reception } from '@/lib/api'
import { formatNumber } from '@/lib/format'

import { groupReceptions, receptionZone } from './findings'

/** Zones of the own half: corner nearest to the left end of the end line. */
const ZONES: [zone: number, x: number, y: number, depth: number][] = [
  [5, 0, 0, 6],
  [6, 3, 0, 6],
  [1, 6, 0, 6],
  [4, 0, 6, 3],
  [3, 3, 6, 3],
  [2, 6, 6, 3],
]

/** Where on its half a team receives well or badly: the redder, the worse. */
export function ReceiveZones({ receptions }: { receptions: Reception[] }) {
  const { t } = useTranslation()
  const groups = groupReceptions(receptions, receptionZone)
  return (
    <CourtDiagram label={t('scout.receiveMap')} from={-1} to={10}>
      {ZONES.map(([zone, x, y, depth]) => {
        const { average = null, rated = 0 } = groups.get(zone) ?? {}
        const middle = -y - depth / 2
        return (
          <g key={zone} textAnchor="middle">
            {average !== null && (
              <rect
                x={x}
                y={-y - depth}
                width={3}
                height={depth}
                fill="var(--danger)"
                opacity={((3 - average) / 3) * 0.6}
              />
            )}
            <text
              x={x + 1.5}
              y={middle + 0.2}
              fontSize={1}
              fill="var(--text)"
              className="font-display font-semibold"
            >
              {average === null ? '—' : formatNumber(average, 1)}
            </text>
            <text x={x + 1.5} y={middle + 0.95} fontSize={0.5} fill="var(--text)">
              {t('scout.zoneCount', { zone, count: rated })}
            </text>
          </g>
        )
      })}
    </CourtDiagram>
  )
}
