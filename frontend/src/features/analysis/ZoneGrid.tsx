import { useTranslation } from 'react-i18next'

import { formatNumber } from '@/lib/format'

// As the player sees the court: front row 4-3-2 at the net, back row 5-6-1.
// DE: Wie der Spieler das Feld sieht: vorne am Netz 4-3-2, hinten 5-6-1.
const GRID = [4, 3, 2, 5, 6, 1]

/** Share of a player's time in each zone of the own half (DESIGN §5, "Zone grid"). */
export function ZoneGrid({ zones }: { zones: Record<number, number> }) {
  const { t } = useTranslation()
  const top = Math.max(...GRID.map((zone) => zones[zone] ?? 0))
  return (
    <div>
      <p className="mb-1 text-center text-xs text-muted-foreground">{t('players.net')}</p>
      <dl className="grid grid-cols-3 gap-0.5 border-t-4 border-foreground pt-0.5">
        {GRID.map((zone) => {
          const share = zones[zone] ?? 0
          return (
            <div key={zone} className="relative overflow-hidden rounded-sm bg-secondary p-2">
              <span
                aria-hidden
                className="absolute inset-0 bg-primary"
                style={{ opacity: top > 0 ? (share / top) * 0.4 : 0 }}
              />
              <dt className="relative text-xs">{t('compare.zone', { zone })}</dt>
              <dd className="relative font-display text-lg font-semibold tabular-nums">
                {t('format.percent', { value: formatNumber(share * 100) })}
              </dd>
            </div>
          )
        })}
      </dl>
    </div>
  )
}
