import type { ReactNode } from 'react'

import { useQuery } from '@tanstack/react-query'
import { Circle, CircleCheck } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'

import { Button, buttonVariants } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { scoreApi, statsApi, type Event, type Video } from '@/lib/api'

import { readiness, type Step } from './readiness'

interface ReadinessCardProps {
  event: Event
  videos: Video[]
  processing: boolean
  onUpload: () => void
  onEditEvent: () => void
  onProcess: () => void
  onPlay: (videoId: string) => void
}

/** What is still missing for full statistics and where to do it; gone once all is done. */
export function ReadinessCard({
  event,
  videos,
  processing,
  onUpload,
  onEditEvent,
  onProcess,
  onPlay,
}: ReadinessCardProps) {
  const { t } = useTranslation()
  const stats = useQuery({
    queryKey: ['event-stats', event.id],
    queryFn: () => statsApi.event(event.id),
  })
  const score = useQuery({ queryKey: ['score', event.id], queryFn: () => scoreApi.event(event.id) })
  // Unknown is not "missing": wait for the numbers instead of flashing a wrong list.
  // DE: Unbekannt ist nicht „fehlt“: auf die Zahlen warten statt eine falsche Liste zu zeigen.
  if (!stats.data || !score.data) {
    return null
  }

  const steps = readiness({
    event,
    videos,
    numbered: Object.values(stats.data.players ?? {}).filter((player) => player.number != null)
      .length,
    rallies: score.data.rallies?.length ?? 0,
  })
  if (steps.every((step) => step.done)) {
    return null
  }
  // Being processed counts as under way, not as something left to do. With one file marked up
  // the start can do the rest, so it comes first then.
  // DE: Läuft die Verarbeitung, ist nichts zu tun. Ist eine Datei markiert, erledigt der Start
  // den Rest und kommt zuerst.
  const next = steps.find(
    (step) =>
      !step.done &&
      step.open &&
      !(step.key === 'processing' && processing) &&
      !(step.key === 'calibration' && step.count![0] > 0),
  )
  const importing = videos.some((video) => video.status === 'imported')

  function detail(step: Step): string {
    if (step.key === 'videos') {
      return step.done ? t('ready.videosCount', { count: step.count![0] }) : t('ready.none')
    }
    if (step.key === 'teams') return step.done ? '' : t('ready.teamsMissing')
    if (step.key === 'numbers') {
      return step.count ? t('ready.numbersOf', { done: step.count[0], total: step.count[1] }) : ''
    }
    if (step.key === 'rallies') return !step.done && step.open ? t('ready.ralliesNone') : ''
    if (step.key === 'processing' && !step.done && processing) return t('ready.processingNow')
    if (step.key === 'calibration' && importing) {
      return t('ready.calibrationWait')
    }
    if (step.key === 'calibration' && !step.done && step.count![0] > 0) {
      return t('ready.calibrationShared', { done: step.count![0], total: step.count![1] })
    }
    return step.count![1] > 0 ? t('ready.of', { done: step.count![0], total: step.count![1] }) : ''
  }

  function action(step: Step): ReactNode {
    if (step.done || !step.open) return null
    const style = step === next ? ({} as const) : ({ size: 'sm', variant: 'outline' } as const)
    const button = (label: string, onClick: () => void) => (
      <Button {...style} onClick={onClick}>
        {label}
      </Button>
    )
    const link = (label: string, screen: string) => (
      <Link to={`/events/${event.id}/videos/${step.videoId}/${screen}`} className={buttonVariants(style)}>
        {label}
      </Link>
    )
    switch (step.key) {
      case 'videos':
        return button(t('event.upload'), onUpload)
      case 'teams':
        return button(t('ready.teamsAction'), onEditEvent)
      case 'calibration':
        return link(t('ready.calibrationAction'), 'calibrate')
      case 'processing':
        return step.videoId && !processing
          ? button(t('ready.processingAction'), onProcess)
          : null
      case 'numbers':
        return link(t('ready.numbersAction'), 'editor')
      case 'rallies':
        return button(t('ready.ralliesAction'), () => onPlay(step.videoId!))
    }
  }

  return (
    <Card>
      {next ? (
        <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
          <div className="min-w-0 flex-1 basis-72">
            <p className="text-sm font-medium text-accent-text">
              {t('ready.next', { no: steps.indexOf(next) + 1, total: steps.length })}
            </p>
            <h2 className="mt-1 text-xl font-semibold">{t(`ready.do.${next.key}`)}</h2>
            <p className="mt-1 max-w-prose text-muted-foreground">{t(`ready.why.${next.key}`)}</p>
          </div>
          {action(next)}
        </div>
      ) : (
        (processing || importing) && (
          <div className="border-b border-border pb-4">
            <p className="text-sm font-medium text-accent-text">{t('ready.waiting')}</p>
            <h2 className="mt-1 text-xl font-semibold">
              {t(processing ? 'ready.waitProcessing' : 'ready.waitImport')}
            </h2>
            <p className="mt-1 max-w-prose text-muted-foreground">
              {t(processing ? 'ready.waitProcessingText' : 'ready.waitImportText')}
            </p>
          </div>
        )
      )}
      <h3 className="mt-4 text-sm font-semibold">{t('ready.title')}</h3>
      <ol className="mt-3 grid gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
        {steps.map((step) => (
          <li key={step.key} className="flex items-start gap-2 text-sm">
            {step.done ? (
              <CircleCheck size={20} className="shrink-0 text-accent-text" aria-label={t('ready.done')} />
            ) : (
              <Circle size={20} className="shrink-0 text-muted-foreground" aria-label={t('ready.todo')} />
            )}
            <div className="min-w-0 flex-1">
              <p className={step.done || step.open ? '' : 'text-muted-foreground'}>
                {t(`ready.${step.key}`)}
              </p>
              <p className="text-xs text-muted-foreground tabular-nums">
                {/* The block above already explains the next step. */}
                {step === next && !step.count ? '' : detail(step)}
              </p>
              <div className="mt-1.5 empty:hidden">{step !== next && action(step)}</div>
            </div>
          </li>
        ))}
      </ol>
    </Card>
  )
}
