import type { ReactNode } from 'react'

interface EmptyStateProps {
  text: string
  /** The one next step (docs/DESIGN.md §5), a button or a link. */
  children?: ReactNode
}

export function EmptyState({ text, children }: EmptyStateProps) {
  return (
    <div className="mt-6 flex flex-col items-center justify-center gap-4 rounded-lg border border-dashed border-border p-6 text-center sm:p-10">
      <p className="max-w-prose text-muted-foreground">{text}</p>
      {children}
    </div>
  )
}
