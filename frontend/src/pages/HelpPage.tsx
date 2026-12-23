import { useTranslation } from 'react-i18next'

import { Card } from '@/components/ui/card'
import { DemoButton } from '@/features/events/DemoButton'

interface Section {
  title: string
  ordered?: boolean
  items: string[]
}

/** The guide (SPEC §9.9). All of its text is in the language file. */
export default function HelpPage() {
  const { t } = useTranslation()
  const sections = t('help.sections', { returnObjects: true }) as Section[]
  const keys = t('help.keys', { returnObjects: true }) as [string, string][]
  return (
    <div className="max-w-3xl">
      <h1 className="text-2xl font-bold md:text-3xl">{t('help.title')}</h1>
      <p className="mt-1 text-muted-foreground">{t('help.intro')}</p>

      <Card className="mt-6 space-y-3 p-4">
        <h2 className="text-lg font-semibold">{t('help.demoTitle')}</h2>
        <p className="text-sm text-muted-foreground">{t('help.demoText')}</p>
        <DemoButton />
      </Card>

      {sections.map(({ title, ordered, items }) => {
        const List = ordered ? 'ol' : 'ul'
        return (
          <section key={title} className="mt-8">
            <h2 className="text-lg font-semibold">{title}</h2>
            <List
              className={`mt-3 space-y-2 pl-5 marker:text-accent-text ${ordered ? 'list-decimal' : 'list-disc'}`}
            >
              {items.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </List>
          </section>
        )
      })}

      <section className="mt-8">
        <h2 className="text-lg font-semibold">{t('help.keysTitle')}</h2>
        <dl className="mt-3 grid grid-cols-[auto_1fr] items-baseline gap-x-4 gap-y-2">
          {keys.map(([key, meaning]) => (
            <div key={key} className="contents">
              <dt>
                <kbd className="rounded border border-border px-1.5 py-0.5 font-sans text-sm">
                  {key}
                </kbd>
              </dt>
              <dd className="text-muted-foreground">{meaning}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  )
}
