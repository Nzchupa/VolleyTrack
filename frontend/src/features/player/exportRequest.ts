import type { ExportOverlay, ExportRequest, ExportResolution } from '@/lib/api'

export type RangeKind = 'all' | 'rally' | 'custom'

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
