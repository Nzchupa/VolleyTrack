import { type ReactNode, useEffect } from 'react'

import { useQueryClient } from '@tanstack/react-query'

import { LOCKED_EVENT } from '@/lib/apiError'

import { LoginScreen } from './LoginScreen'
import { showLocked, useAuthStatus } from './useAuth'

/**
 * Sign-in screen instead of the app while it is locked. The API refuses everything then;
 * this only shows it. The address stays, so signing in leads back to the same page.
 * DE: Anmeldung statt App, solange sie gesperrt ist. Die eigentliche Sperre ist die API.
 */
export function PasswordGate({ children }: { children: ReactNode }) {
  const client = useQueryClient()
  const status = useAuthStatus()

  useEffect(() => {
    const onLocked = () => showLocked(client)
    window.addEventListener(LOCKED_EVENT, onLocked)
    return () => window.removeEventListener(LOCKED_EVENT, onLocked)
  }, [client])

  if (status.isPending) {
    return null
  }
  // Without an answer the pages say themselves that the app cannot be reached.
  // DE: Ohne Antwort melden die Seiten selbst, dass die App nicht erreichbar ist.
  if (status.data?.password_set && !status.data.signed_in) {
    return <LoginScreen />
  }
  return children
}
