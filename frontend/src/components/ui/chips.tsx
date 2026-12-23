import { cn } from '@/lib/utils'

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
        <button
          key={item.value}
          type="button"
          aria-pressed={item.value === value}
          onClick={() => onChange(item.value)}
          className={cn(
            'min-h-11 rounded-full border px-3 text-sm tabular-nums transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring lg:min-h-9',
            item.value === value
              ? 'border-transparent bg-primary font-medium text-primary-foreground'
              : 'border-input hover:bg-accent',
          )}
        >
          {item.label}
        </button>
      ))}
    </div>
  )
}
