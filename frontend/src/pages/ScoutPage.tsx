import type { ReactNode } from 'react'

import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'

import { BackButton } from '@/components/BackButton'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Chip } from '@/components/ui/chips'
import { attacksOf } from '@/features/actions/attacks'
import { PairsTable } from '@/features/actions/PairsTable'
import { ShotMap } from '@/features/actions/ShotView'
import { SituationTable } from '@/features/actions/SituationTable'
import { ENOUGH, findingsOf, type Findings } from '@/features/scout/findings'
import { ReceiveZones } from '@/features/scout/ReceiveZones'
import { ScoutPlayers } from '@/features/scout/ScoutPlayers'
import { scoutApi, teamsApi, type ScoutEvent } from '@/lib/api'
import { formatDate, formatNumber } from '@/lib/format'

const hasPlay = (event: ScoutEvent) => event.shots.length + event.receptions.length > 0

/** How one team plays, over the chosen matches: to prepare for a match against it. */
export default function ScoutPage() {
  const { teamId } = useParams<{ teamId: string }>()
  const { t } = useTranslation()
  const navigate = useNavigate()
  // Chosen matches in the address, so that "Назад" from a video finds the same view.
  // DE: Gewählte Spiele in der Adresse, damit „Назад“ aus dem Video dieselbe Ansicht findet.
  const [params, setParams] = useSearchParams()
  const scout = useQuery({ queryKey: ['scout', teamId], queryFn: () => scoutApi.team(teamId!) })
  const teams = useQuery({ queryKey: ['teams'], queryFn: teamsApi.list })
  const team = teams.data?.find((item) => item.id === teamId)

  const usable = scout.data?.events.filter(hasPlay) ?? []
  const missing = scout.data?.events.filter((event) => !hasPlay(event)) ?? []
  const wanted = params.get('events')?.split(',') ?? []
  const picked = usable.filter((event) => wanted.includes(event.event_id))
  const events = picked.length > 0 ? picked : usable
  const choose = (ids: string[]) =>
    setParams(ids.length > 0 ? { events: ids.join(',') } : {}, { replace: true })
  const toggle = (id: string) => {
    const ids = picked.map((event) => event.event_id)
    choose(ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id])
  }

  const shots = events.flatMap((event) => event.shots)
  const receptions = events.flatMap((event) => event.receptions)
  const touches = [...shots, ...receptions]
  const unchecked = touches.filter((item) => item.source === 'auto').length
  const eventOf = new Map(
    events.flatMap((event) =>
      [...event.shots, ...event.receptions].map((item) => [item.video_id, event.event_id]),
    ),
  )
  const watch = (videoId: string, time: number) =>
    navigate(
      `/events/${eventOf.get(videoId)}?tab=videos&video=${videoId}&t=${time.toFixed(1)}`,
    )
  const failed = [scout, teams].find((query) => query.isError && !query.data)

  return (
    <div>
      <BackButton fallback="/teams" />
      <h1 className="text-2xl font-bold md:text-3xl">
        {t('scout.title', { team: scout.data?.team ?? '…' })}
      </h1>
      {failed ? (
        <ErrorState error={failed.error!} onRetry={() => void failed.refetch()} />
      ) : !scout.data || !teams.data ? (
        <p className="mt-4 text-muted-foreground">{t('common.loading')}</p>
      ) : !team || usable.length === 0 ? (
        <EmptyState text={t(missing.length > 0 ? 'scout.noActions' : 'scout.empty')}>
          <Link
            to={missing.length > 0 ? `/events/${missing[0].event_id}` : '/'}
            className={buttonVariants()}
          >
            {t(missing.length > 0 ? 'scout.openMatch' : 'pages.queue.toEvents')}
          </Link>
        </EmptyState>
      ) : (
        <div className="mt-4 space-y-8">
          <div className="space-y-2">
            <div role="group" aria-label={t('scout.matches')} className="flex flex-wrap gap-2">
              <Chip pressed={picked.length === 0} onClick={() => choose([])}>
                {t('scout.allMatches', { count: usable.length })}
              </Chip>
              {usable.length > 1 &&
                usable.map((event) => (
                  <Chip
                    key={event.event_id}
                    pressed={picked.includes(event)}
                    onClick={() => toggle(event.event_id)}
                  >
                    {[event.date && formatDate(event.date), event.opponent ?? event.title]
                      .filter(Boolean)
                      .join(' · ')}
                  </Chip>
                ))}
            </div>
            {missing.length > 0 && (
              <p className="text-sm text-muted-foreground">
                {t('scout.missing', {
                  titles: missing.map((event) => `«${event.title}»`).join(', '),
                })}
              </p>
            )}
          </div>

          <Section title={t('scout.main')}>
            <Card>
              <FindingList findings={findingsOf(events)} />
            </Card>
            <p className="text-sm text-muted-foreground">
              {t('scout.mainHint', { count: ENOUGH })}
              {unchecked > 0 &&
                ` ${t('scout.unchecked', { count: unchecked, total: touches.length })}`}
            </p>
          </Section>

          <Section title={t('scout.players')}>
            <ScoutPlayers team={team} shots={shots} receptions={receptions} />
          </Section>

          <Section title={t('shots.views.shots')}>
            <ShotMap all={shots} teams={[team]} onWatch={watch} />
          </Section>

          <div className="grid items-start gap-8 lg:grid-cols-2">
            <Section title={t('scout.receive')}>
              {receptions.some((item) => item.quality !== null && item.from) ? (
                <>
                  <div className="max-w-md">
                    <ReceiveZones receptions={receptions} />
                  </div>
                  <p className="text-sm text-muted-foreground">{t('scout.receiveHint')}</p>
                </>
              ) : (
                <p className="text-sm text-muted-foreground">{t('scout.noReceptions')}</p>
              )}
            </Section>
            <Section title={t('attacks.situations')}>
              <Card>
                <SituationTable attacks={attacksOf(shots)} />
              </Card>
              <p className="text-sm text-muted-foreground">{t('attacks.situationsHint')}</p>
            </Section>
          </div>

          <Section title={t('shots.views.pairs')}>
            <PairsTable shots={shots} teams={[team]} onWatch={watch} />
          </Section>
        </div>
      )}
    </div>
  )
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="min-w-0 space-y-3">
      <h2 className="text-xl font-semibold">{title}</h2>
      {children}
    </section>
  )
}

/** The findings in plain sentences. */
function FindingList({ findings }: { findings: Findings }) {
  const { t } = useTranslation()
  const percent = (share: number) => formatNumber(share * 100)
  const most = ({ count, of }: { count: number; of: number }) => ({
    count,
    total: of,
    share: percent(count / of),
  })
  const weakest = ({ value, average, rated }: NonNullable<Findings['receiver']>) => ({
    value,
    average: formatNumber(average, 1),
    count: rated,
  })
  const { attacker, attackSide, attackZone, passes, pair } = findings
  const { serveZone, receiver, receiveZone, serve, receive } = findings
  const lines = [
    attacker &&
      t('scout.finding.attacker', {
        ...most(attacker),
        number: attacker.value,
        efficiency: percent(attacker.efficiency),
      }),
    attackSide &&
      t('scout.finding.attackSide', {
        ...most(attackSide),
        side: t(`scout.side.${attackSide.value}`),
      }),
    attackZone && t('scout.finding.attackZone', { ...most(attackZone), zone: attackZone.value }),
    pair && t('scout.finding.pair', pair),
    passes &&
      t('scout.finding.passes', { good: percent(passes.good), bad: percent(passes.bad) }),
    serveZone && t('scout.finding.serveZone', { ...most(serveZone), zone: serveZone.value }),
    receiver && t('scout.finding.receiver', weakest(receiver)),
    receiveZone && t('scout.finding.receiveZone', weakest(receiveZone)),
    receive &&
      t('scout.finding.receive', { ...receive, share: percent(receive.won / receive.of) }),
    serve && t('scout.finding.serve', { ...serve, share: percent(serve.won / serve.of) }),
  ].filter(Boolean)
  if (lines.length === 0) {
    return <p>{t('scout.tooLittle')}</p>
  }
  return (
    <ul className="list-disc space-y-2 pl-5 marker:text-accent-text">
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  )
}
