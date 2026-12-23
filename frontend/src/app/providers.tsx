import type { ReactNode } from 'react'

import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { I18nextProvider } from 'react-i18next'
import { Toaster } from 'sonner'

import { ThemeProvider } from '@/app/theme'
import { ConfirmHost } from '@/components/ConfirmHost'
import i18n from '@/i18n'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: { retry: false, refetchOnWindowFocus: false },
  },
})

export function Providers({ children }: { children: ReactNode }) {
  return (
    <ThemeProvider>
      <QueryClientProvider client={queryClient}>
        <I18nextProvider i18n={i18n}>
          {children}
          <ConfirmHost />
          <Toaster richColors position="bottom-right" />
        </I18nextProvider>
      </QueryClientProvider>
    </ThemeProvider>
  )
}
