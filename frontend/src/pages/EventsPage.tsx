import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'

export default function EventsPage() {
  const { t } = useTranslation()
  return (
    <div>
      <h1 className="text-2xl font-bold md:text-3xl">{t('pages.events.title')}</h1>
      <div className="mt-6 flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-border p-10 text-center">
        <p className="text-muted-foreground">{t('pages.events.empty')}</p>
        <Button>{t('pages.events.action')}</Button>
      </div>
    </div>
  )
}
