import { useTranslation } from 'react-i18next'
import { NavLink, Outlet } from 'react-router-dom'
import {
  CalendarDays,
  CircleHelp,
  GitCompare,
  ListTodo,
  Lock,
  Settings,
  Users,
  type LucideIcon,
} from 'lucide-react'

import { ThemeToggle } from '@/app/theme'
import { Button, buttonVariants } from '@/components/ui/button'
import { useAuthStatus, useLock } from '@/features/auth/useAuth'
import { useJobWatch } from '@/features/jobs/useJobWatch'
import { cn } from '@/lib/utils'

interface NavItem {
  to: string
  key: string
  icon: LucideIcon
}

const NAV: NavItem[] = [
  { to: '/', key: 'nav.events', icon: CalendarDays },
  { to: '/teams', key: 'nav.teams', icon: Users },
  { to: '/compare', key: 'nav.compare', icon: GitCompare },
  { to: '/queue', key: 'nav.queue', icon: ListTodo },
  { to: '/settings', key: 'nav.settings', icon: Settings },
]

/** Outside the main navigation: the bottom bar of a phone has no room for a sixth item. */
function HelpLink() {
  const { t } = useTranslation()
  return (
    <NavLink
      to="/help"
      className={({ isActive }) =>
        cn(buttonVariants({ variant: 'ghost', size: 'sm' }), isActive && 'text-accent-text')
      }
    >
      <CircleHelp size={18} strokeWidth={1.75} aria-hidden />
      {t('nav.help')}
    </NavLink>
  )
}

/** Only there once a password is set in the settings. */
function LockButton({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation()
  const lock = useLock()
  if (!useAuthStatus().data?.password_set) {
    return null
  }
  return (
    <Button
      variant="ghost"
      size={compact ? 'icon' : 'sm'}
      disabled={lock.isPending}
      data-leaves
      onClick={() => lock.mutate()}
      title={compact ? t('auth.lock') : undefined}
      aria-label={compact ? t('auth.lock') : undefined}
    >
      <Lock size={18} strokeWidth={1.75} aria-hidden />
      {!compact && t('auth.lock')}
    </Button>
  )
}

export function Layout() {
  const { t } = useTranslation()
  const percent = useJobWatch()
  /** Beside "Обробка" while something runs, so that it can be seen from every page. */
  const progress = (key: string) =>
    key === 'nav.queue' &&
    percent !== null && (
      <span className="font-medium tabular-nums">
        <span aria-hidden>{t('nav.progress', { percent })}</span>
        <span className="sr-only">{t('nav.progressLabel', { percent })}</span>
      </span>
    )
  return (
    <div className="flex min-h-screen">
      {/* Desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-60 flex-col border-r border-border p-4 lg:flex">
        <div className="px-2 py-3 font-display text-2xl font-bold">{t('app.name')}</div>
        <nav className="flex flex-1 flex-col gap-1 py-2">
          {NAV.map(({ to, key, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              className={({ isActive }) =>
                cn(
                  'flex items-center gap-3 rounded-md px-3 py-2 text-sm',
                  isActive
                    ? 'bg-primary text-primary-foreground'
                    : 'text-muted-foreground hover:bg-accent hover:text-accent-foreground',
                )
              }
            >
              <Icon size={18} strokeWidth={1.75} aria-hidden />
              <span className="flex-1">{t(key)}</span>
              {progress(key)}
            </NavLink>
          ))}
        </nav>
        <div className="flex flex-col items-start gap-1 border-t border-border pt-2">
          <LockButton />
          <HelpLink />
          <ThemeToggle side="top" />
        </div>
      </aside>

      {/* Main column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile header */}
        <header className="flex flex-wrap items-center justify-between border-b border-border px-4 py-3 lg:hidden">
          <span className="font-display text-xl font-bold">{t('app.name')}</span>
          <div className="flex items-center gap-1">
            <LockButton compact />
            <HelpLink />
            <ThemeToggle />
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 pb-24 md:px-6 lg:pb-6">
          <Outlet />
        </main>
      </div>

      {/* Mobile bottom navigation */}
      <nav className="fixed inset-x-0 bottom-0 flex border-t border-border bg-background lg:hidden">
        {NAV.map(({ to, key, icon: Icon }) => (
          <NavLink
            key={to}
            to={to}
            end={to === '/'}
            className={({ isActive }) =>
              cn(
                'flex flex-auto flex-col items-center gap-1 px-1 py-2 text-[min(0.75rem,13px)]',
                isActive ? 'text-accent-text' : 'text-muted-foreground',
              )
            }
          >
            <Icon size={20} strokeWidth={1.75} aria-hidden />
            {progress(key) || t(key)}
          </NavLink>
        ))}
      </nav>
    </div>
  )
}
