import { type FormEvent, useState } from 'react'

import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { ThemeToggle } from '@/app/theme'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { authApi } from '@/lib/api'

import { PasswordField } from './PasswordField'
import { setAuthStatus } from './useAuth'

export function LoginScreen() {
  const { t } = useTranslation()
  const client = useQueryClient()
  const [password, setPassword] = useState('')
  const [remember, setRemember] = useState(false)
  const login = useMutation({
    mutationFn: () => authApi.login(password, remember),
    onSuccess: (status) => setAuthStatus(client, status),
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    if (password && !login.isPending) login.mutate()
  }

  return (
    <main className="flex min-h-screen flex-col items-center justify-center gap-4 p-4">
      <h1 className="font-display text-3xl font-bold">{t('app.name')}</h1>
      <Card className="w-full max-w-sm sm:p-6">
        <form onSubmit={submit} className="space-y-4">
          <PasswordField
            label={t('auth.password')}
            value={password}
            onChange={(value) => {
              setPassword(value)
              login.reset()
            }}
            autoComplete="current-password"
            error={login.error?.message}
            autoFocus
          />
          <label className="flex min-h-11 items-center gap-3 text-sm lg:min-h-0">
            <input
              type="checkbox"
              className="size-5 accent-primary"
              checked={remember}
              onChange={(event) => setRemember(event.target.checked)}
            />
            {t('auth.remember')}
          </label>
          <Button type="submit" className="w-full" disabled={!password || login.isPending}>
            {login.isPending ? t('auth.signingIn') : t('auth.signIn')}
          </Button>
        </form>
        <details className="mt-4 text-sm text-muted-foreground">
          <summary className="cursor-pointer py-2">{t('auth.forgot')}</summary>
          <p className="mt-1">{t('auth.forgotText')}</p>
        </details>
      </Card>
      <ThemeToggle />
    </main>
  )
}
