import { useTranslation } from 'react-i18next'

import type { Shot } from '@/lib/api'
import { cn } from '@/lib/utils'

import { bySituation, SITUATIONS } from './attacks'
import { Efficiency, Points } from './AttackShare'

/** One team's attacks after a reception (good or bad) and out of the running game. */
export function SituationTable({ attacks }: { attacks: Shot[] }) {
  const { t } = useTranslation()
  const summaries = bySituation(attacks)
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b border-border text-right text-muted-foreground">
          <th scope="col" className="py-2 pr-2 text-left font-medium">
            {t('attacks.when')}
          </th>
          <th scope="col" className="p-2 font-medium">
            {t('actions.column.attacks')}
          </th>
          <th scope="col" className="p-2 font-medium">
            {t('attacks.points')}
          </th>
          <th scope="col" className="py-2 pl-2 font-medium">
            {t('shots.efficiency')}
          </th>
        </tr>
      </thead>
      <tbody>
        {SITUATIONS.map((situation) => {
          const part = situation === 'goodPass' || situation === 'badPass'
          return (
            <tr key={situation} className="border-b border-border text-right tabular-nums">
              <th
                scope="row"
                className={cn(
                  'py-2 pr-2 text-left font-normal',
                  part && 'pl-4 text-muted-foreground',
                )}
              >
                {t(`attacks.situation.${situation}`)}
              </th>
              <td className="p-2">{summaries[situation].total}</td>
              <td className="p-2">
                <Points of={summaries[situation]} />
              </td>
              <td className="py-2 pl-2">
                <Efficiency of={summaries[situation]} />
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}
