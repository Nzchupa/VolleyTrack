import { useEffect, useId, useRef, useState, type ReactNode } from 'react'

import { ChevronDown } from 'lucide-react'

import { Button } from '@/components/ui/button'

/** Button that opens a small panel; it stays open while things inside are clicked. */
export function Popover({ label, children }: { label: string; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const id = useId()

  useEffect(() => {
    if (!open) {
      return
    }
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [open])

  return (
    <div
      ref={rootRef}
      className="relative"
      onKeyDown={(event) => {
        if (open && event.key === 'Escape') {
          event.stopPropagation()
          setOpen(false)
          triggerRef.current?.focus()
        }
      }}
    >
      <Button
        ref={triggerRef}
        type="button"
        variant="outline"
        size="sm"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((value) => !value)}
      >
        {label}
        <ChevronDown size={16} aria-hidden />
      </Button>
      {open && (
        <div
          id={id}
          role="group"
          aria-label={label}
          className="absolute left-0 top-full z-40 mt-1 w-max max-w-[calc(100vw-2rem)] space-y-2 rounded-md border border-border bg-popover p-3 shadow-lg"
        >
          {children}
        </div>
      )}
    </div>
  )
}
