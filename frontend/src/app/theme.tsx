import { createContext, useContext, useEffect, useLayoutEffect, useState, type ReactNode } from 'react'

import { useTranslation } from 'react-i18next'
import { Monitor, Moon, Sun, type LucideIcon } from 'lucide-react'

import { Menu } from '@/components/ui/menu'

type Theme = 'dark' | 'light' | 'system'
type ResolvedTheme = 'dark' | 'light'

const STORAGE_KEY = 'volleytrack.theme'

interface ThemeContextValue {
  theme: Theme
  resolvedTheme: ResolvedTheme
  setTheme: (theme: Theme) => void
}

const ThemeContext = createContext<ThemeContextValue | null>(null)

function getSystemTheme(): ResolvedTheme {
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

function readStoredTheme(): Theme {
  const stored = window.localStorage.getItem(STORAGE_KEY)
  return stored === 'light' || stored === 'system' ? stored : 'dark'
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(readStoredTheme)
  const [systemTheme, setSystemTheme] = useState<ResolvedTheme>(getSystemTheme)

  const resolvedTheme: ResolvedTheme = theme === 'system' ? systemTheme : theme

  // Layout effect: canvases redraw in their own effects, which run before a parent's, and
  // must already read the new colours.
  // DE: Layout-Effekt: Canvas zeichnen in eigenen Effekten neu, die vor dem des Elternteils
  // laufen, und müssen schon die neuen Farben lesen.
  useLayoutEffect(() => {
    window.localStorage.setItem(STORAGE_KEY, theme)
    document.documentElement.dataset.theme = resolvedTheme
  }, [theme, resolvedTheme])

  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)')
    const onChange = () => setSystemTheme(media.matches ? 'dark' : 'light')
    media.addEventListener('change', onChange)
    return () => media.removeEventListener('change', onChange)
  }, [])

  return (
    <ThemeContext.Provider value={{ theme, resolvedTheme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme(): ThemeContextValue {
  const context = useContext(ThemeContext)
  if (!context) {
    throw new Error('useTheme must be used within a ThemeProvider')
  }
  return context
}

const ICONS: Record<Theme, LucideIcon> = { dark: Moon, light: Sun, system: Monitor }

export function ThemeToggle({ side = 'bottom' }: { side?: 'top' | 'bottom' }) {
  const { theme, setTheme } = useTheme()
  const { t } = useTranslation()
  const icon = (value: Theme) => {
    const Icon = ICONS[value]
    return <Icon size={18} strokeWidth={1.75} aria-hidden />
  }
  return (
    <Menu
      label={t('theme.toggle')}
      side={side}
      align={side === 'top' ? 'left' : 'right'}
      triggerProps={{ size: 'sm' }}
      trigger={
        <>
          {icon(theme)}
          <span>{t(`theme.${theme}`)}</span>
        </>
      }
      items={(['dark', 'light', 'system'] as const).map((value) => ({
        key: value,
        label: t(`theme.${value}`),
        icon: icon(value),
        checked: value === theme,
        onSelect: () => setTheme(value),
      }))}
    />
  )
}
