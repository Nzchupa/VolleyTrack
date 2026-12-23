import type { ReactNode } from 'react'

import { COURT_LINES, COURT_LENGTH_M, COURT_WIDTH_M, NET_Y_M } from '@/lib/court'
import { cn } from '@/lib/utils'

import { SIDE_M } from './place'

interface CourtDiagramProps {
  label: string
  /** What of the length is shown, in metres from the own end line. */
  from: number
  to: number
  children: ReactNode
  className?: string
}

/**
 * The court from above with the team playing upwards. The unit is a metre and y points down as
 * everywhere in SVG, so a place is drawn at (x_m, -y_m). SVG and not canvas like the other
 * courts, because every line on it can be clicked.
 * DE: Das Feld von oben, das Team spielt nach oben. Einheit ist der Meter, y zeigt wie immer in
 * SVG nach unten, ein Ort liegt also bei (x_m, -y_m). SVG statt Canvas, weil jede Linie
 * anklickbar ist.
 */
export function CourtDiagram({ label, from, to, children, className }: CourtDiagramProps) {
  return (
    <svg
      role="group"
      aria-label={label}
      viewBox={`${-SIDE_M} ${-to} ${COURT_WIDTH_M + 2 * SIDE_M} ${to - from}`}
      className={cn('w-full rounded-lg border border-border', className)}
      style={{ backgroundColor: 'var(--court-free-zone)' }}
    >
      <rect
        x={0}
        y={-COURT_LENGTH_M}
        width={COURT_WIDTH_M}
        height={COURT_LENGTH_M}
        fill="var(--court-floor)"
      />
      {COURT_LINES.map(([x1, y1, x2, y2]) => (
        <line
          key={`${x1} ${y1} ${x2} ${y2}`}
          x1={x1}
          y1={-y1}
          x2={x2}
          y2={-y2}
          stroke="var(--court-line)"
          strokeWidth={0.04}
          opacity={0.6}
        />
      ))}
      <line
        x1={-0.5}
        y1={-NET_Y_M}
        x2={COURT_WIDTH_M + 0.5}
        y2={-NET_Y_M}
        stroke="var(--court-net)"
        strokeWidth={0.14}
      />
      {children}
    </svg>
  )
}
