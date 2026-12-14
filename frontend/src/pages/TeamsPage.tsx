import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'

export default function TeamsPage() {
  const { t } = useTranslation()
  return (
    <div>
      <h1 className="text-2xl font-bold md:text-3xl">{t('pages.teams.title')}</h1>
      <div className="mt-6 flex flex-col items-center justify-center gap-3 rounded-lg border border-dashed border-border p-10 text-center">
        <p className="text-muted-foreground">{t('pages.teams.empty')}</p>
        <Button>{t('pages.teams.action')}</Button>
      </div>
    </div>
  )
}
