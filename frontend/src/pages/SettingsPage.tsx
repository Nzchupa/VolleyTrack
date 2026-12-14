import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { useTheme } from '@/app/theme'
import { Label } from '@/components/ui/label'
import { Select } from '@/components/ui/select'
import { settingsApi } from '@/lib/api'

export default function SettingsPage() {
  const { t } = useTranslation()
  const { theme, setTheme } = useTheme()
  const queryClient = useQueryClient()

  const settings = useQuery({ queryKey: ['settings'], queryFn: settingsApi.get })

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
          <Label>{t('settings.theme')}</Label>
          <Select
            value={theme}
            onChange={(event) => setTheme(event.target.value as 'dark' | 'light' | 'system')}
          >
            <option value="dark">{t('theme.dark')}</option>
            <option value="light">{t('theme.light')}</option>
            <option value="system">{t('theme.system')}</option>
          </Select>
        </div>

        <div className="space-y-2">
          <Label>{t('settings.defaultPreset')}</Label>
          <Select
            value={defaultPreset}
            onChange={(event) => save.mutate({ default_preset: { value: event.target.value } })}
          >
            <option value="fast">{t('preset.fast')}</option>
            <option value="balanced">{t('preset.balanced')}</option>
            <option value="accurate">{t('preset.accurate')}</option>
          </Select>
        </div>
      </div>
    </div>
  )
}
