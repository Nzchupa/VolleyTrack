import {
  useEffect,
  useId,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react'

import { Check } from 'lucide-react'

import { Button, type ButtonProps } from '@/components/ui/button'
import { cn } from '@/lib/utils'

export interface MenuItem {
  key: string
  label: string
  icon?: ReactNode
  onSelect: () => void
  disabled?: boolean
  /** Why it is disabled, or what it does; shown under the label. */
  hint?: string
  destructive?: boolean
  /** Set for a choice of one: the current one gets a tick. */
  checked?: boolean
}

interface MenuProps {
  /** Name of the button for screen readers. */
  label: string
  trigger: ReactNode
  triggerProps?: Pick<ButtonProps, 'variant' | 'size' | 'className'>
  items: MenuItem[]
  side?: 'top' | 'bottom'
  align?: 'left' | 'right'
}

/** Button with a list of actions; arrows, Home, End and Esc work as in any menu. */
export function Menu({
  label,
  trigger,
  triggerProps,
  items,
  side = 'bottom',
  align = 'right',
}: MenuProps) {
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const triggerRef = useRef<HTMLButtonElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const id = useId()

  const entries = () => [
    ...(listRef.current?.querySelectorAll<HTMLElement>('button:not([disabled])') ?? []),
  ]

  useEffect(() => {
    if (!open) {
      return
    }
    const list = listRef.current
    const current = list?.querySelector<HTMLElement>('[aria-checked="true"]')
    ;(current ?? list?.querySelector<HTMLElement>('button:not([disabled])'))?.focus()
    const onPointerDown = (event: PointerEvent) => {
      if (!rootRef.current?.contains(event.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('pointerdown', onPointerDown)
    return () => document.removeEventListener('pointerdown', onPointerDown)
  }, [open])

  function close() {
    setOpen(false)
    triggerRef.current?.focus()
  }

  function onKeyDown(event: KeyboardEvent) {
    if (!open) {
      return
    }
    const list = entries()
    const at = list.indexOf(document.activeElement as HTMLElement)
    const target = {
      ArrowDown: list[(at + 1) % list.length],
      ArrowUp: list[(at - 1 + list.length) % list.length],
      Home: list[0],
      End: list[list.length - 1],
    }[event.key]
    if (target) {
      event.preventDefault()
      target.focus()
    } else if (event.key === 'Escape') {
      event.stopPropagation()
      close()
    } else if (event.key === 'Tab') {
      setOpen(false)
    }
  }

  return (
    <div ref={rootRef} className="relative" onKeyDown={onKeyDown}>
      <Button
        ref={triggerRef}
        type="button"
        variant="ghost"
        size="icon"
        {...triggerProps}
        aria-label={label}
        title={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? id : undefined}
        onClick={() => setOpen((value) => !value)}
      >
        {trigger}
      </Button>
      {open && (
        <div
          ref={listRef}
          id={id}
          role="menu"
          aria-label={label}
          className={cn(
            'absolute z-40 min-w-48 rounded-md border border-border bg-popover p-1 shadow-lg',
            side === 'top' ? 'bottom-full mb-1' : 'top-full mt-1',
            align === 'right' ? 'right-0' : 'left-0',
          )}
        >
          {items.map((item) => (
            <button
              key={item.key}
              type="button"
              role={item.checked === undefined ? 'menuitem' : 'menuitemradio'}
              aria-checked={item.checked}
              tabIndex={-1}
              disabled={item.disabled}
              onClick={() => {
                close()
                item.onSelect()
              }}
              className={cn(
                'flex min-h-11 w-full items-center gap-2 whitespace-nowrap rounded px-3 py-1.5 text-left text-sm hover:bg-accent focus-visible:bg-accent focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50 lg:min-h-9',
                item.destructive && 'text-destructive',
              )}
            >
              {item.icon}
              <span className="flex-1">
                {item.label}
                {item.hint && (
                  <span className="block max-w-56 whitespace-normal text-xs text-muted-foreground">
                    {item.hint}
                  </span>
                )}
              </span>
              {item.checked && <Check size={16} aria-hidden />}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
