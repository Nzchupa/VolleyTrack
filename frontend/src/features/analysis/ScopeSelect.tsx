import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { scoreApi } from '@/lib/api'
import { formatClock } from '@/lib/format'

interface ScopeSelectProps {
  eventId: string
  value: string
  onChange: (value: string) => void
}

/** Whole event, one set or one rally. */
export function ScopeSelect({ eventId, value, onChange }: ScopeSelectProps) {
  const { t } = useTranslation()
  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const rallies = score.data?.rallies ?? []
  if (rallies.length === 0) {
    return null
  }
  const sets = score.data?.sets ?? []
  return (
    <div className="max-w-xs space-y-2">
      <Label htmlFor="stats-scope">{t('scope.label')}</Label>
      <Select id="stats-scope" value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">{t('scope.all')}</option>
        {sets.length > 0 && (
          <optgroup label={t('scope.sets')}>
            {sets.map((set) => (
              <option key={set.set_no} value={`set:${set.set_no}`}>
                {t('scope.set', { no: set.set_no, a: set.points[0], b: set.points[1] })}
              </option>
            ))}
          </optgroup>
        )}
        <optgroup label={t('scope.rallies')}>
          {rallies.map((rally, index) => (
            <option key={rally.id} value={`rally:${rally.id}`}>
              {[
                `№${index + 1}`,
                rally.set_no && t('formation.set', { no: rally.set_no }),
                formatClock(rally.frame_start / rally.fps),
              ]
                .filter(Boolean)
                .join(' · ')}
            </option>
          ))}
        </optgroup>
      </Select>
    </div>
  )
}
