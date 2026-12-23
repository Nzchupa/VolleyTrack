import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode } from 'react'

import { X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]):not([type="hidden"]), select:not([disabled]), textarea:not([disabled])'

interface DialogProps {
  open: boolean
  onClose: () => void
  title: string
  children: ReactNode
  className?: string
}

function Dialog({ open, ...props }: DialogProps) {
  return open ? <DialogPanel {...props} /> : null
}

function DialogPanel({ onClose, title, children, className }: Omit<DialogProps, 'open'>) {
  const { t } = useTranslation()
  const titleId = useId()
  const panelRef = useRef<HTMLDivElement>(null)
  const bodyRef = useRef<HTMLDivElement>(null)

  // Focus goes into the dialog and back to where it came from, so the keyboard never
  // ends up behind it.
  // DE: Der Fokus geht in den Dialog und danach zurück, damit die Tastatur nie dahinter landet.
  useEffect(() => {
    const before = document.activeElement
    const first = bodyRef.current?.querySelector<HTMLElement>(FOCUSABLE)
    ;(first ?? panelRef.current)?.focus()
    return () => {
      if (before instanceof HTMLElement) {
        before.focus()
      }
    }
  }, [])

  function onKeyDown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.stopPropagation()
      onClose()
      return
    }
    if (event.key !== 'Tab' || !panelRef.current) {
      return
    }
    const items = [...panelRef.current.querySelectorAll<HTMLElement>(FOCUSABLE)]
    const first = items[0]
    const last = items[items.length - 1]
    const active = document.activeElement
    if (event.shiftKey ? active === first || active === panelRef.current : active === last) {
      event.preventDefault()
      ;(event.shiftKey ? last : first)?.focus()
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div className="absolute inset-0 bg-black/50" onClick={onClose} aria-hidden />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal
        aria-labelledby={titleId}
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className={cn(
          'relative z-10 max-h-full w-full max-w-md overflow-y-auto rounded-lg border border-border bg-card p-4 focus:outline-none sm:p-6',
          className,
        )}
      >
        <div className="mb-4 flex items-center justify-between gap-2">
          <h2 id={titleId} className="text-xl font-semibold">
            {title}
          </h2>
          <Button variant="ghost" size="icon" onClick={onClose} aria-label={t('common.close')}>
            <X size={18} />
          </Button>
        </div>
        <div ref={bodyRef}>{children}</div>
      </div>
    </div>
  )
}

export { Dialog }
