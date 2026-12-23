import { useTranslation } from 'react-i18next'

import { Chips } from '@/components/ui/chips'
import { Select } from '@/components/ui/select'
import type { Team } from '@/lib/api'

interface TeamPlayerFilterProps {
  teams: Team[]
  teamId: string
  onTeamChange: (teamId: string) => void
  numbers: number[]
  /** Empty: the whole team. */
  number: string
  onNumberChange: (number: string) => void
}

export function TeamPlayerFilter({
  teams,
  teamId,
  onTeamChange,
  numbers,
  number,
  onNumberChange,
}: TeamPlayerFilterProps) {
  const { t } = useTranslation()
  return (
    <>
      <Chips
        label={t('shots.team')}
        value={teamId}
        onChange={onTeamChange}
        items={teams.map((team) => ({ value: team.id, label: team.name }))}
      />
      <Select
        className="w-44"
        aria-label={t('shots.player')}
        value={number}
        onChange={(event) => onNumberChange(event.target.value)}
      >
        <option value="">{t('shots.allPlayers')}</option>
        {numbers.map((value) => (
          <option key={value} value={value}>
            №{value}
          </option>
        ))}
      </Select>
    </>
  )
}
