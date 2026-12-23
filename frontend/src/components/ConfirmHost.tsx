import { useEffect, useState } from 'react'

import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'

import { setConfirmHost, type Question } from './confirm'

/** Shows the questions of ``confirmAction``; mounted once in the providers. */
export function ConfirmHost() {
  const { t } = useTranslation()
  const [question, setQuestion] = useState<Question | null>(null)

  useEffect(() => {
    setConfirmHost((next) =>
      setQuestion((previous) => {
        previous?.answer(false)
        return next
      }),
    )
    return () => setConfirmHost(null)
  }, [])

  function answer(yes: boolean) {
    question?.answer(yes)
    setQuestion(null)
  }

  return (
    <Dialog open={question !== null} onClose={() => answer(false)} title={t('confirm.title')}>
      <p className="text-sm">{question?.text}</p>
      <div className="mt-6 flex justify-end gap-2">
        {/* First, so Enter pressed by habit deletes nothing. */}
        <Button variant="outline" onClick={() => answer(false)}>
          {t('common.cancel')}
        </Button>
        <Button variant="destructive" onClick={() => answer(true)}>
          {question?.action}
        </Button>
      </div>
    </Dialog>
  )
}
