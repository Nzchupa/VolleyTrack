import { useTranslation } from 'react-i18next'

import { Chips } from '@/components/ui/chips'
import { Select } from '@/components/ui/select'
import type { Highlights, Team } from '@/lib/api'

import { ACTION_GROUPS, inGroup, type ActionGroup } from './reelRows'

const COUNTS = [5, 10, 20]
const GROUPS = [...(Object.keys(ACTION_GROUPS) as (keyof typeof ACTION_GROUPS)[]), 'all'] as const

interface BestControlsProps {
  count: number
  onCountChange: (count: number) => void
  teams: Team[]
  /** Only rallies won by this team; empty: both. */
  pointsOf: string
  onPointsOfChange: (teamId: string) => void
}

/** How many of the best rallies, and whose points. */
export function BestControls({
  count,
  onCountChange,
  teams,
  pointsOf,
  onPointsOfChange,
}: BestControlsProps) {
  const { t } = useTranslation()
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Chips
          label={t('reel.count')}
          items={COUNTS.map((value) => ({
            value: String(value),
            label: t('reel.best', { count: value }),
          }))}
          value={String(count)}
          onChange={(value) => onCountChange(Number(value))}
        />
        {teams.length > 0 && (
          <Select
            className="w-full sm:w-56"
            aria-label={t('reel.pointsOf')}
            value={pointsOf}
            onChange={(event) => onPointsOfChange(event.target.value)}
          >
            <option value="">{t('reel.anyPoints')}</option>
            {teams.map((team) => (
              <option key={team.id} value={team.id}>
                {`${t('reel.pointsOf')}: ${team.name}`}
              </option>
            ))}
          </Select>
        )}
      </div>
      <p className="text-xs text-muted-foreground">{t('reel.bestHint')}</p>
    </div>
  )
}

interface PlayerControlsProps {
  actions: Highlights['actions']
  teams: Team[]
  playerKey: string
  onPlayerChange: (key: string) => void
  group: ActionGroup
  onGroupChange: (group: ActionGroup) => void
  onlyWon: boolean
  onOnlyWonChange: (onlyWon: boolean) => void
}

/** Whose actions, which ones, and whether only those that brought a point. */
export function PlayerControls({
  actions,
  teams,
  playerKey,
  onPlayerChange,
  group,
  onGroupChange,
  onlyWon,
  onOnlyWonChange,
}: PlayerControlsProps) {
  const { t } = useTranslation()
  const wanted = actions.filter((a) => inGroup(a.kind, group) && (!onlyWon || a.won))
  return (
    <div className="space-y-2">
      <Chips
        label={t('reel.group')}
        items={GROUPS.map((value) => ({
          value,
          label: value === 'all' ? t('reel.allActions') : t(`actions.column.${value}`),
        }))}
        value={group}
        onChange={(value) => onGroupChange(value as ActionGroup)}
      />
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Select
          className="w-full sm:w-64"
          aria-label={t('reel.player')}
          value={playerKey}
          onChange={(event) => onPlayerChange(event.target.value)}
        >
          {teams.map((team) => {
            const own = actions.filter((action) => action.team_id === team.id)
            const count = (number: number | null) =>
              wanted.filter((a) => a.team_id === team.id && a.number === number).length
            const numbers = [...new Set(own.map((action) => action.number))].sort(
              (a, b) => (a ?? Infinity) - (b ?? Infinity),
            )
            return own.length === 0 ? null : (
              <optgroup key={team.id} label={team.name}>
                {numbers.map((number) => (
                  <option key={number} value={`player:${team.id}:${number}`}>
                    {number === null
                      ? t('reel.noNumber', { count: count(null) })
                      : t('reel.playerCount', { number, count: count(number) })}
                  </option>
                ))}
                <option value={`player:${team.id}:all`}>
                  {t('reel.wholeTeam', {
                    count: wanted.filter((action) => action.team_id === team.id).length,
                  })}
                </option>
              </optgroup>
            )
          })}
        </Select>
        <label className="flex min-h-11 items-center gap-2 text-sm lg:min-h-8">
          <input
            type="checkbox"
            checked={onlyWon}
            onChange={(event) => onOnlyWonChange(event.target.checked)}
          />
          {t('reel.onlyWon')}
        </label>
      </div>
      <p className="text-xs text-muted-foreground">{t('reel.playerHint')}</p>
    </div>
  )
}
