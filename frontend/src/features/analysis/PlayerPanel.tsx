import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'

import { ErrorState } from '@/components/ErrorState'
import { buttonVariants } from '@/components/ui/button'
import { heatmapApi, type PlayerActions, type PlayerMeasures, type PlayerStats } from '@/lib/api'
import { durationText, formatNumber } from '@/lib/format'
import { cn } from '@/lib/utils'

import { HeatmapCanvas } from './HeatmapCanvas'
import { MeasuresSection } from './MeasuresSection'
import { parseScope } from './scope'
import { ZoneGrid } from './ZoneGrid'

interface PlayerPanelProps {
  eventId: string
  part: string
  player: PlayerStats
  teamName: string
  /** Null: nothing was tagged for this player. */
  actions: PlayerActions | null
  /** Undefined: no jump and no serve of this player was measured. */
  measures?: PlayerMeasures
  /** Opens a video at a time. */
  onWatch: (videoId: string, time: number) => void
  /** False while the player's numbers still belong to the part shown before. */
  ready: boolean
}

/** Everything about one player in the chosen part of the event. */
export function PlayerPanel({
  eventId,
  part,
  player,
  teamName,
  actions,
  measures,
  onWatch,
  ready,
}: PlayerPanelProps) {
  const { t } = useTranslation()
  const heatmap = useQuery({
    queryKey: ['heatmap', eventId, player.key, part],
    queryFn: () => heatmapApi.get(eventId, player.key, parseScope(part)),
    // Until the new part has loaded, the player may not be in it.
    // DE: Bis der neue Abschnitt geladen ist, kommt der Spieler darin vielleicht nicht vor.
    enabled: ready,
  })
  const kmh = (mps: number) => t('format.kmh', { value: formatNumber(mps * 3.6, 1) })
  const tiles = [
    [
      t('players.time'),
      player.visible_s < 60
        ? t('format.seconds', { value: formatNumber(player.visible_s, 1) })
        : durationText(t, player.visible_s),
    ],
    [t('players.distance'), t('format.metres', { value: formatNumber(player.distance_m) })],
    [t('players.maxSpeed'), kmh(player.max_speed_mps)],
    [t('players.avgSpeed'), kmh(player.avg_speed_mps)],
    [t('profile.perMin'), t('format.metres', { value: formatNumber(player.distance_per_min, 1) })],
    [t('players.sprints'), String(player.sprints)],
  ]
  const done = actions && [
    [t('actions.column.points'), actions.points],
    [t('actions.column.serves'), actions.serves],
    [t('actions.aces'), actions.aces],
    [t('actions.column.receptions'), actions.receptions],
    [t('actions.column.sets'), actions.sets],
    [t('actions.column.attacks'), actions.attacks],
    [t('actions.column.tips'), actions.tips],
    [t('actions.column.blocks'), actions.blocks],
    [t('actions.column.digs'), actions.digs],
    [t('actions.column.errors'), actions.errors],
  ]

  return (
    <section
      aria-label={`${player.label} · ${teamName}`}
      className="grid gap-4 sm:grid-cols-2 lg:grid-cols-1"
    >
      <div className="space-y-4">
        <h2 className="font-display text-xl font-semibold">
          {player.label} <span className="text-muted-foreground">· {teamName}</span>
        </h2>
        <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
          {tiles.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-muted-foreground">{label}</dt>
              <dd className="font-display text-xl font-semibold tabular-nums">{value}</dd>
            </div>
          ))}
        </dl>
        {done && (
          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 border-t border-border pt-3 text-sm">
            {done.map(([label, value]) => (
              <div key={label} className="flex justify-between gap-2">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="font-medium tabular-nums">{value}</dd>
              </div>
            ))}
          </dl>
        )}
        {measures && <MeasuresSection measures={measures} onWatch={onWatch} />}
        {player.number != null && player.team_id && (
          <Link
            to={`/teams/${player.team_id}/players/${player.number}`}
            className={cn(buttonVariants({ size: 'sm', variant: 'outline' }), 'w-full')}
          >
            {t('profile.link')}
          </Link>
        )}
        {actions && (
          <Link
            to={`/events/${eventId}?tab=reel&cut=player&player=${player.key}`}
            className={cn(buttonVariants({ size: 'sm', variant: 'outline' }), 'w-full')}
          >
            {t('reel.cutPlayer')}
          </Link>
        )}
      </div>
      <div className="space-y-4">
        <div>
          <h3 className="mb-2 text-sm font-semibold">{t('players.zones')}</h3>
          <ZoneGrid zones={player.zones_pct} />
        </div>
        <div>
          <h3 className="mb-2 text-sm font-semibold">{t('players.heatmap')}</h3>
          <div className="mx-auto max-w-52">
            {heatmap.data ? (
              <HeatmapCanvas heatmap={heatmap.data.heatmap} />
            ) : heatmap.isError ? (
              <ErrorState error={heatmap.error} onRetry={() => void heatmap.refetch()} />
            ) : (
              <p className="text-sm text-muted-foreground">{t('common.loading')}</p>
            )}
          </div>
        </div>
      </div>
    </section>
  )
}
