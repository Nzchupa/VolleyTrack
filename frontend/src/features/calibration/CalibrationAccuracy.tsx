import { useTranslation } from 'react-i18next'

import type { CalibrationQuality } from '@/lib/api'
import { formatNumber } from '@/lib/format'

export const RECOMMENDED_POINTS = 6
// Up to here a position error does not matter for zones and distance, above it does.
// DE: Bis hier stört der Positionsfehler Zonen und Distanz nicht, darüber schon.
const GOOD_CM = 20
const BAD_CM = 40

/** How well the clicked court points agree, in centimetres on the floor. */
export function CalibrationAccuracy({ quality }: { quality: CalibrationQuality }) {
  const { t } = useTranslation()
  const { error_cm, point_errors } = quality
  const names = Object.keys(point_errors)
  const missing = RECOMMENDED_POINTS - names.length
  const misplaced = names.filter((name) => !point_errors[name].used)
  const sorted = [...names].sort((a, b) => point_errors[b].error_cm - point_errors[a].error_cm)
  const level =
    error_cm === null ? null : error_cm <= GOOD_CM ? 'good' : error_cm <= BAD_CM ? 'fair' : 'bad'
  const colour = { good: 'text-primary', fair: 'text-warning', bad: 'text-destructive' }

  return (
    <div className="space-y-1 text-sm">
      {level && error_cm !== null && (
        <p className={colour[level]}>
          {t('calibration.accuracy.error', { value: formatNumber(Math.max(1, error_cm)) })}{' '}
          {t(`calibration.accuracy.${level}`)}
        </p>
      )}
      {error_cm === null && <p className="text-warning">{t('calibration.fewPoints')}</p>}
      {error_cm !== null && missing > 0 && (
        <p className="text-muted-foreground">{t('calibration.accuracy.addPoints')}</p>
      )}
      {misplaced.map((name) => (
        <p key={name} role="alert" className="text-destructive">
          {t('calibration.accuracy.misplaced', { point: t(`calibration.points.${name}`) })}
        </p>
      ))}
      {error_cm !== null && (
        <details>
          <summary className="cursor-pointer text-muted-foreground">
            {t('calibration.accuracy.byPoint')}
          </summary>
          <ul className="mt-1 max-w-sm space-y-0.5">
            {sorted.map((name) => (
              <li key={name} className="flex justify-between gap-4">
                <span>{t(`calibration.points.${name}`)}</span>
                <span className="tabular-nums">
                  {t('calibration.accuracy.cm', { value: formatNumber(point_errors[name].error_cm) })}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
