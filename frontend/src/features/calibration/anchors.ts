/** Players clicked on the calibration frame, as edited in the calibration page. */

/** A player clicked on the frame, being edited (not saved yet). */
export interface DraftAnchor {
  key: string
  x_px: number
  y_px: number
  // '' = team of the side of the net the click is on.
  team_id: string
  number: string
  libero: boolean
  // Zone the server matched on save (whole-team matching); null for unsaved clicks.
  savedZone: number | null
}

/** Draft plus what the calibration says about it (side, court position, zone). */
export interface ResolvedAnchor extends DraftAnchor {
  side: 'near' | 'far' | null
  zone: number | null
  effectiveTeamId: string | null
}

export function anchorLabel(anchor: DraftAnchor, index: number): string {
  const base = anchor.number.trim() || `${index + 1}?`
  return anchor.libero ? `${base}L` : base
}
