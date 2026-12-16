import type { ExportOverlay, ExportRequest, ExportResolution } from '@/lib/api'

export type RangeKind = 'all' | 'rally' | 'custom'

/** m:ss for a time in seconds. */
export function formatClock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds))
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, '0')}`
}

export function formatMegabytes(bytes: number): string {
  return new Intl.NumberFormat('uk-UA', { maximumFractionDigits: 1 }).format(bytes / 1024 / 1024)
}

/** Request body for the chosen options; time range only for the custom range. */
export function buildExportRequest(options: {
  overlay: ExportOverlay
  labels: boolean
  minimap: boolean
  allPeople?: boolean
  ball?: boolean
  resolution: ExportResolution
  range: RangeKind
  rallyId: string
  fromS: number
  toS: number
}): ExportRequest {
  const body: ExportRequest = {
    overlay: options.overlay,
    labels: options.labels,
    minimap: options.minimap,
    resolution: options.resolution,
  }
  if (options.allPeople) {
    body.all_people = true
  }
  if (options.ball === false) {
    body.ball = false
  }
  if (options.range === 'rally' && options.rallyId) {
    body.rally_id = options.rallyId
  } else if (options.range === 'custom') {
    body.from_s = options.fromS
    body.to_s = options.toS
  }
  return body
}
