import { ArrowLeft } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

/**
 * "Назад": goes back in history when the user came from inside the app, otherwise to
 * ``fallback`` (e.g. a page opened from a bookmark or a fresh tab).
 */
export function BackButton({
  fallback,
  mayLeave,
}: {
  fallback: string
  /** Asked first where the page holds unsaved work. */
  mayLeave?: () => Promise<boolean>
}) {
  const { t } = useTranslation()
  const navigate = useNavigate()

  async function goBack() {
    if (mayLeave && !(await mayLeave())) {
      return
    }
    // React Router stores the history index in window.history.state.idx.
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0
    if (idx > 0) {
      navigate(-1)
    } else {
      navigate(fallback)
    }
  }

  return (
    <button
      type="button"
      onClick={() => void goBack()}
      className="mb-2 inline-flex min-h-11 items-center gap-1 rounded-md px-1 py-1 text-sm text-muted-foreground hover:text-foreground lg:min-h-0"
    >
      <ArrowLeft size={16} />
      {t('common.back')}
    </button>
  )
}
