import type { TFunction } from 'i18next'

/**
 * Readable job error: known errors are translated by the code they start with
 * ("cloud_outdated: …"), others are shown as they are.
 * DE: Lesbarer Job-Fehler: bekannte Fehler werden über ihren Code übersetzt.
 */
export function jobErrorText(t: TFunction, error: string | null | undefined): string | null {
  if (!error) return null
  const code = error.split(':')[0].trim().replace(/ /g, '_')
  return t(`job.error.${code}`, { defaultValue: error })
}
