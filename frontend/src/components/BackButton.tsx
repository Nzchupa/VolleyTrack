import { ArrowLeft } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'

/**
 * "Назад": goes back in history when the user came from inside the app, otherwise to
 * ``fallback`` (e.g. a page opened from a bookmark or a fresh tab).
 */
export function BackButton({ fallback }: { fallback: string }) {
  const { t } = useTranslation()
  const navigate = useNavigate()

  function goBack() {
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
      onClick={goBack}
      className="mb-2 inline-flex items-center gap-1 rounded-md px-1 py-1 text-sm text-muted-foreground hover:text-foreground"
    >
      <ArrowLeft size={16} />
      {t('common.back')}
    </button>
  )
}
