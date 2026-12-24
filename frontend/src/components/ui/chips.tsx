import type { ReactNode } from 'react'

import { cn } from '@/lib/utils'

interface ChipProps {
  pressed: boolean
  onClick: () => void
  children: ReactNode
}

export function Chip({ pressed, onClick, children }: ChipProps) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={onClick}
      className={cn(
        'min-h-11 rounded-full border px-3 text-sm tabular-nums transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-9',
        pressed
          ? 'border-transparent bg-primary font-medium text-primary-foreground'
          : 'border-input hover:bg-accent',
      )}
    >
      {children}
    </button>
  )
}

interface ChipsProps {
  label: string
  items: { value: string; label: string }[]
  value: string
  onChange: (value: string) => void
}

/** One choice out of a few, all of them visible (a select hides them behind a click). */
export function Chips({ label, items, value, onChange }: ChipsProps) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      {items.map((item) => (
        <Chip key={item.value} pressed={item.value === value} onClick={() => onChange(item.value)}>
          {item.label}
        </Chip>
      ))}
    </div>
  )
}
