import { type QueryClient, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { authApi, type AuthStatus } from '@/lib/api'

const KEY = ['auth']

export function useAuthStatus() {
  return useQuery({
    queryKey: KEY,
    queryFn: authApi.status,
    // Locked in another tab or expired: noticed on coming back to this one.
    refetchOnWindowFocus: true,
  })
}

export function setAuthStatus(client: QueryClient, status: AuthStatus) {
  // A status asked for before must not overwrite the newer one.
  // DE: Ein vorher angefragter Status darf den neueren nicht überschreiben.
  void client.cancelQueries({ queryKey: KEY })
  client.setQueryData(KEY, status)
}

/** Shows the sign-in screen and forgets everything loaded, so nothing stays readable. */
export function showLocked(client: QueryClient) {
  setAuthStatus(client, { password_set: true, signed_in: false })
  client.removeQueries({ predicate: (query) => query.queryKey[0] !== KEY[0] })
  toast.dismiss()
}

export function useLock() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: authApi.logout,
    onSuccess: () => showLocked(client),
    onError: (error) => toast.error(error.message),
  })
}
