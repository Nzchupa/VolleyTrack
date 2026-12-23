import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { Chips } from '@/components/ui/chips'
import { Select } from '@/components/ui/select'
import { scoreApi } from '@/lib/api'
import { formatClock } from '@/lib/format'

interface ScopeSelectProps {
  eventId: string
  value: string
  onChange: (value: string) => void
  /** Off where a single rally says nothing. */
  withRallies?: boolean
}

/** Whole event, one set or one rally. Sets are buttons: they are what people switch between. */
export function ScopeSelect({ eventId, value, onChange, withRallies = true }: ScopeSelectProps) {
  const { t } = useTranslation()
  const score = useQuery({ queryKey: ['score', eventId], queryFn: () => scoreApi.event(eventId) })
  const rallies = score.data?.rallies ?? []
  const sets = score.data?.sets ?? []
  if (rallies.length === 0 || (!withRallies && sets.length === 0)) {
    return null
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Chips
        label={t('scope.label')}
        value={value}
        onChange={onChange}
        items={[
          { value: '', label: t('scope.all') },
          ...sets.map((set) => ({
            value: `set:${set.set_no}`,
            label: t('scope.set', { no: set.set_no, a: set.points[0], b: set.points[1] }),
          })),
        ]}
      />
      {withRallies && (
        <Select
          className="w-52"
          aria-label={t('scope.rally')}
          value={value.startsWith('rally:') ? value : ''}
          onChange={(event) => onChange(event.target.value)}
        >
          <option value="">{t('scope.rally')}</option>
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
        </Select>
      )}
    </div>
  )
}
