import type { ReactNode } from 'react'

import { useTranslation } from 'react-i18next'

import { DemoButton } from './DemoButton'

/** Instead of an empty list: what the program does, in three steps, and where to begin. */
export function FirstSteps({ children }: { children: ReactNode }) {
  const { t } = useTranslation()
  const steps = t('pages.events.how', { returnObjects: true }) as { title: string; text: string }[]
  return (
    <section className="mt-6 space-y-6 rounded-lg border border-border bg-card p-4 sm:p-8">
      <div>
        <h2 className="text-xl font-semibold">{t('pages.events.howTitle')}</h2>
        <p className="mt-1 text-muted-foreground">{t('pages.events.empty')}</p>
      </div>
      <ol className="grid gap-6 md:grid-cols-3">
        {steps.map((step, index) => (
          <li key={step.title} className="flex gap-3">
            <span
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-primary font-display text-lg font-bold text-primary-foreground"
              aria-hidden
            >
              {index + 1}
            </span>
            <div>
              <h3 className="font-semibold">{step.title}</h3>
              <p className="mt-1 text-sm text-muted-foreground">{step.text}</p>
            </div>
          </li>
        ))}
      </ol>
      <div className="flex flex-wrap items-center gap-2">
        {children}
        <DemoButton />
      </div>
      <p className="text-sm text-muted-foreground">{t('pages.events.tryDemo')}</p>
    </section>
  )
}
