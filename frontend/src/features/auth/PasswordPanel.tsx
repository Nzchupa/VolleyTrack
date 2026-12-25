import { type FormEvent, useState } from 'react'

import { useMutation, useQueryClient } from '@tanstack/react-query'
import { KeyRound, LockOpen } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { Dialog } from '@/components/ui/dialog'
import { authApi } from '@/lib/api'

import { PasswordField } from './PasswordField'
import { setAuthStatus, useAuthStatus } from './useAuth'

const MIN_LENGTH = 6
type Action = 'enable' | 'change' | 'disable'

/** Settings section: switch the password of the app on, change it, switch it off (D69). */
export function PasswordPanel() {
  const { t } = useTranslation()
  const status = useAuthStatus()
  const [action, setAction] = useState<Action | null>(null)
  if (!status.data) {
    return null
  }
  return (
    <section className="mt-8" aria-labelledby="password-title">
      <h2 id="password-title" className="text-lg font-semibold">
        {t('auth.title')}
      </h2>
      <p className="mt-2 max-w-prose text-sm text-muted-foreground">{t('auth.about')}</p>
      {status.data.password_set && <p className="mt-2 text-sm font-medium">{t('auth.isOn')}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        {status.data.password_set ? (
          <>
            <Button variant="outline" onClick={() => setAction('change')}>
              <KeyRound size={16} aria-hidden />
              {t('auth.change')}
            </Button>
            <Button variant="outline" onClick={() => setAction('disable')}>
              <LockOpen size={16} aria-hidden />
              {t('auth.disable')}
            </Button>
          </>
        ) : (
          <Button variant="outline" onClick={() => setAction('enable')}>
            <KeyRound size={16} aria-hidden />
            {t('auth.enable')}
          </Button>
        )}
      </div>
      <Dialog
        open={action !== null}
        onClose={() => setAction(null)}
        title={action ? t(`auth.${action}`) : ''}
      >
        {action && <PasswordForm action={action} onDone={() => setAction(null)} />}
      </Dialog>
    </section>
  )
}

function PasswordForm({ action, onDone }: { action: Action; onDone: () => void }) {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [repeat, setRepeat] = useState('')
  const [problem, setProblem] = useState<'tooShort' | 'different' | null>(null)

  const save = useMutation({
    mutationFn: () =>
      authApi.setPassword(
        action === 'disable' ? null : next,
        action === 'enable' ? null : current,
      ),
    onSuccess: (status) => {
      setAuthStatus(client, status)
      toast.success(t(`auth.${action}d`))
      onDone()
    },
  })

  function edit(set: (value: string) => void) {
    return (value: string) => {
      set(value)
      setProblem(null)
      save.reset()
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (save.isPending) {
      return
    }
    if (action !== 'disable') {
      // Characters as the server counts them, not UTF-16 units.
      // DE: Zeichen, wie der Server sie zählt, keine UTF-16-Einheiten.
      const found = [...next].length < MIN_LENGTH ? 'tooShort' : next !== repeat ? 'different' : null
      setProblem(found)
      if (found) {
        return
      }
    }
    save.mutate()
  }

  // Everything the server refuses here is about the present password, except when there is none.
  // DE: Was der Server hier ablehnt, betrifft das jetzige Passwort, außer es gibt keines.
  const refused = save.error?.message
  return (
    <form onSubmit={submit} className="space-y-4">
      {action !== 'enable' && (
        <PasswordField
          label={t('auth.current')}
          value={current}
          onChange={edit(setCurrent)}
          autoComplete="current-password"
          error={refused}
        />
      )}
      {action !== 'disable' && (
        <>
          <PasswordField
            label={t('auth.new')}
            value={next}
            onChange={edit(setNext)}
            autoComplete="new-password"
            hint={t('auth.newHint', { count: MIN_LENGTH })}
            error={
              problem === 'tooShort'
                ? t('auth.tooShort', { count: MIN_LENGTH })
                : action === 'enable'
                  ? refused
                  : undefined
            }
          />
          <PasswordField
            label={t('auth.repeat')}
            value={repeat}
            onChange={edit(setRepeat)}
            autoComplete="new-password"
            error={problem === 'different' ? t('auth.different') : undefined}
          />
        </>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone}>
          {t('common.cancel')}
        </Button>
        <Button type="submit" disabled={save.isPending || (action !== 'enable' && !current)}>
          {t(`auth.${action}`)}
        </Button>
      </div>
    </form>
  )
}
