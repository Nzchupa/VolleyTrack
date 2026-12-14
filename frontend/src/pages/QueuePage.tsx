import { useTranslation } from 'react-i18next'

export default function QueuePage() {
  const { t } = useTranslation()
  return (
    <div>
      <h1 className="text-2xl font-bold md:text-3xl">{t('pages.queue.title')}</h1>
      <div className="mt-6 flex items-center justify-center rounded-lg border border-dashed border-border p-10 text-center">
        <p className="text-muted-foreground">{t('pages.queue.empty')}</p>
      </div>
    </div>
  )
}
