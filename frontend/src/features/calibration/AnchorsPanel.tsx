import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import type { Team } from '@/lib/api'

import { NumberChoices } from './NumberChoices'
import { anchorLabel, type DraftAnchor, type ResolvedAnchor } from './anchors'

interface AnchorsPanelProps {
  anchors: ResolvedAnchor[]
  teams: Team[]
  sideTeams: { near: string | null; far: string | null }
  savedFrames: number[]
  frameIdx: number
  saving: boolean
  // Number read on a marked player without one, and the numbers their team played with.
  hints: Record<string, number>
  choices: (teamId: string | null) => number[]
  onChange: (key: string, patch: Partial<DraftAnchor>) => void
  onRemove: (key: string) => void
  onSave: () => void
  onDeleteFrame: () => void
  onGoToFrame: (frameIdx: number) => void
}

/** List of the players clicked on the calibration frame: team, number, libero, zone. */
export function AnchorsPanel({
  anchors,
  teams,
  sideTeams,
  savedFrames,
  frameIdx,
  saving,
  hints,
  choices,
  onChange,
  onRemove,
  onSave,
  onDeleteFrame,
  onGoToFrame,
}: AnchorsPanelProps) {
  const { t } = useTranslation()
  const teamName = (id: string | null) => teams.find((team) => team.id === id)?.name ?? null
  const eventTeams = [sideTeams.near, sideTeams.far].filter((id): id is string => Boolean(id))

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">{t('calibration.players.hint')}</p>

      {savedFrames.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted-foreground">{t('calibration.players.frames')}</span>
          {savedFrames.map((frame) => (
            <button
              key={frame}
              type="button"
              onClick={() => onGoToFrame(frame)}
              className={
                frame === frameIdx
                  ? 'rounded-full bg-primary px-3 py-1 text-primary-foreground'
                  : 'rounded-full bg-secondary px-3 py-1'
              }
            >
              {frame}
            </button>
          ))}
        </div>
      )}

      {anchors.length === 0 ? (
        <p className="text-sm">{t('calibration.players.empty')}</p>
      ) : (
        <ul className="space-y-2">
          {anchors.map((anchor, index) => {
            const autoTeam = anchor.side ? teamName(sideTeams[anchor.side]) : null
            return (
              <li
                key={anchor.key}
                className="flex flex-wrap items-center gap-2 rounded-md border border-border p-2"
              >
                <span
                  className={
                    anchor.side === 'far'
                      ? 'w-10 text-sm font-bold text-warning'
                      : 'w-10 text-sm font-bold text-primary'
                  }
                >
                  {anchorLabel(anchor, index)}
                </span>
                <Select
                  className="w-40"
                  aria-label={t('calibration.players.team')}
                  value={anchor.team_id}
                  onChange={(event) => onChange(anchor.key, { team_id: event.target.value })}
                >
                  <option value="">
                    {autoTeam
                      ? t('calibration.players.auto', { team: autoTeam })
                      : t('calibration.players.autoSide', {
                          side: t(`calibration.players.${anchor.side ?? 'near'}`),
                        })}
                  </option>
                  {(eventTeams.length > 0 ? eventTeams : teams.map((team) => team.id)).map((id) => (
                    <option key={id} value={id}>
                      {teamName(id)}
                    </option>
                  ))}
                </Select>
                <Input
                  className="w-20"
                  inputMode="numeric"
                  aria-label={t('calibration.players.number')}
                  placeholder={t('calibration.players.number')}
                  value={anchor.number}
                  onChange={(event) =>
                    onChange(anchor.key, {
                      number: event.target.value.replace(/\D/g, '').slice(0, 2),
                    })
                  }
                />
                {!anchor.number &&
                  (hints[anchor.key] !== undefined ? (
                    <Button
                      size="sm"
                      onClick={() => onChange(anchor.key, { number: String(hints[anchor.key]) })}
                    >
                      {t('calibration.suggest.isIt', { number: hints[anchor.key] })}{' '}
                      {t('calibration.suggest.yes')}
                    </Button>
                  ) : (
                    <NumberChoices
                      numbers={choices(anchor.effectiveTeamId)}
                      onPick={(number) => onChange(anchor.key, { number: String(number) })}
                    />
                  ))}
                <label className="flex items-center gap-1 text-sm">
                  <input
                    type="checkbox"
                    checked={anchor.libero}
                    onChange={(event) => onChange(anchor.key, { libero: event.target.checked })}
                  />
                  {t('calibration.players.libero')}
                </label>
                {anchor.zone !== null && !anchor.libero && (
                  <span className="text-sm text-muted-foreground">
                    {t('calibration.players.zone', { zone: anchor.zone })}
                  </span>
                )}
                <Button
                  variant="ghost"
                  size="sm"
                  className="ml-auto"
                  aria-label={t('calibration.players.remove')}
                  onClick={() => onRemove(anchor.key)}
                >
                  ✕
                </Button>
              </li>
            )
          })}
        </ul>
      )}

      <div className="flex flex-wrap gap-2">
        <Button onClick={onSave} disabled={saving}>
          {t('calibration.players.save')}
        </Button>
        {savedFrames.includes(frameIdx) && (
          <Button variant="outline" onClick={onDeleteFrame} disabled={saving}>
            {t('calibration.players.delete')}
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">{t('calibration.players.reprocessHint')}</p>
    </div>
  )
}
