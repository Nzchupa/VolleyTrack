import i18n from '@/i18n'

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message)
  }
}

/** Sent when the API answers "password required": the app shows the sign-in screen. */
export const LOCKED_EVENT = 'volleytrack:locked'

function detailOf(body: string): string | null {
  try {
    const detail = (JSON.parse(body) as { detail?: unknown }).detail
    return typeof detail === 'string' ? detail : null
  } catch {
    return null
  }
}

/**
 * Error with a text the user can read: known answers of the API are translated by their
 * `detail`, unknown ones get a sentence for their status plus the detail, never raw JSON.
 * DE: Fehler mit lesbarem Text: bekannte API-Antworten werden über `detail` übersetzt,
 * unbekannte bekommen einen Satz je Status plus Detail, nie rohes JSON.
 */
export function apiError(status: number, body = ''): ApiError {
  if (status === 401) {
    window.dispatchEvent(new Event(LOCKED_EVENT))
  }
  const detail = detailOf(body)
  const slug = detail?.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')
  if (slug && i18n.exists(`apiError.detail.${slug}`)) {
    return new ApiError(status, i18n.t(`apiError.detail.${slug}`))
  }
  const kind =
    status === 0
      ? 'offline'
      : status >= 500
        ? 'server'
        : status === 404
          ? 'notFound'
          : status === 422
            ? 'invalid'
            : 'other'
  const text = i18n.t(`apiError.${kind}`, { status })
  return new ApiError(status, detail ? `${text} (${detail})` : text)
}

/** The video has not been processed or calibrated yet: an expected state, not a failure. */
export function notReady(error: Error): boolean {
  return error instanceof ApiError && error.status === 404
}
