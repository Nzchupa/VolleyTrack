import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { ErrorState } from '@/components/ErrorState'
import { useTheme } from '@/app/theme'
import { TEXT_SIZES, useTextSize } from '@/app/textSize'
import { Chips } from '@/components/ui/chips'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { PasswordPanel } from '@/features/auth/PasswordPanel'
import { BackupsPanel } from '@/features/backups/BackupsPanel'
import { settingsApi, storageApi } from '@/lib/api'
import { formatBytes } from '@/lib/format'

export default function SettingsPage() {
  const { t } = useTranslation()
  const { theme, setTheme } = useTheme()
  const [textSize, setTextSize] = useTextSize()
  const queryClient = useQueryClient()

  const settings = useQuery({ queryKey: ['settings'], queryFn: settingsApi.get })
  const storage = useQuery({ queryKey: ['storage'], queryFn: storageApi.usage })

  const save = useMutation({
    mutationFn: (values: Record<string, unknown>) => settingsApi.put(values),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['settings'] })
      toast.success(t('common.saved'))
    },
    onError: (error) => toast.error(error.message),
  })

  const defaultPreset =
    (settings.data?.default_preset as { value?: string } | undefined)?.value ?? 'balanced'

  return (
    <div>
      <h1 className="text-2xl font-bold md:text-3xl">{t('pages.settings.title')}</h1>
      <div className="mt-6 max-w-sm space-y-6">
        <div className="space-y-2">
          <Label htmlFor="settings-theme">{t('settings.theme')}</Label>
          <Select
            id="settings-theme"
            value={theme}
            onChange={(event) => setTheme(event.target.value as 'dark' | 'light' | 'system')}
          >
            <option value="dark">{t('theme.dark')}</option>
            <option value="light">{t('theme.light')}</option>
            <option value="system">{t('theme.system')}</option>
          </Select>
        </div>

        <div className="space-y-2">
          <p className="text-sm font-medium">{t('settings.textSize')}</p>
          <Chips
            label={t('settings.textSize')}
            items={TEXT_SIZES.map((size) => ({ value: size, label: t(`settings.textSizes.${size}`) }))}
            value={textSize}
            onChange={(value) => setTextSize(value as typeof textSize)}
          />
        </div>

        <div className="space-y-2">
          <Label htmlFor="settings-preset">{t('settings.defaultPreset')}</Label>
          <Select
            id="settings-preset"
            value={defaultPreset}
            disabled={!settings.data}
            onChange={(event) => save.mutate({ default_preset: { value: event.target.value } })}
          >
            <option value="fast">{t('preset.fast')}</option>
            <option value="balanced">{t('preset.balanced')}</option>
            <option value="accurate">{t('preset.accurate')}</option>
            <option value="eco">{t('preset.eco')}</option>
            <option value="cloud">{t('preset.cloud')}</option>
          </Select>
          <p className="text-sm text-muted-foreground">{t(`preset.about.${defaultPreset}`)}</p>
          {settings.isError && (
            <ErrorState error={settings.error} onRetry={() => void settings.refetch()} />
          )}
        </div>
      </div>

      <PasswordPanel />

      <BackupsPanel />

      <div className="mt-8">
        <h2 className="text-lg font-semibold">{t('settings.storage')}</h2>
        {storage.isError && (
          <ErrorState error={storage.error} onRetry={() => void storage.refetch()} />
        )}
        {storage.data && (
          <p className="mt-2 text-sm text-muted-foreground">
            {t('settings.totalStorage', { size: formatBytes(storage.data.total_bytes) })}
          </p>
        )}
        <div className="mt-3 space-y-2">
          {storage.data?.events.map((event) => (
            <div
              key={event.event_id}
              className="flex items-center justify-between rounded-md border border-border bg-card p-3 text-sm"
            >
              <span>{event.title}</span>
              <span className="tabular-nums text-muted-foreground">
                {formatBytes(event.size_bytes)}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
