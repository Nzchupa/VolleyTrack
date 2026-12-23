import type { TFunction } from 'i18next'

/**
 * Readable job error: known errors are translated by the code they start with
 * ("cloud_outdated: …"), others by the step that failed.
 * DE: Lesbarer Job-Fehler: bekannte Fehler über ihren Code, andere über den Schritt.
 */
export function jobErrorText(
  t: TFunction,
  error: string | null | undefined,
  kind?: string,
): string | null {
  if (!error) return null
  if (/out of memory/i.test(error)) return t('job.error.out_of_memory')
  if (/no space left/i.test(error)) return t('job.error.disk_full')
  const code = error.split(':')[0].trim().replace(/ /g, '_')
  const fallback = kind ? t(`job.failed.${kind}`, { defaultValue: error }) : error
  return t(`job.error.${code}`, { defaultValue: fallback })
}
