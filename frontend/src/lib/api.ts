/** Typed API client for the VolleyTrack backend. */

import type { Lens } from '@/lib/court'

import { ApiError, apiError, notReady } from './apiError'

const BASE = '/api'

export { ApiError, notReady }

/** fetch that turns "no answer at all" into a readable error. */
function send(path: string, options?: RequestInit): Promise<Response> {
  return fetch(`${BASE}${path}`, options).catch(() => {
    throw apiError(0)
  })
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await send(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...options.headers },
  })
  if (!response.ok) {
    throw apiError(response.status, await response.text())
  }
  if (response.status === 204) {
    return undefined as T
  }
  return response.json() as Promise<T>
}

export interface AuthStatus {
  password_set: boolean
  signed_in: boolean
}

export const authApi = {
  status: () => request<AuthStatus>('/auth/status'),
  login: (password: string, remember: boolean) =>
    request<AuthStatus>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ password, remember }),
    }),
  logout: () => request<void>('/auth/logout', { method: 'POST' }),
  /** `next` null removes the password; `current` is needed once one is set. */
  setPassword: (next: string | null, current: string | null) =>
    request<AuthStatus>('/auth/password', {
      method: 'PUT',
      body: JSON.stringify({ new: next, current }),
    }),
}

export interface Team {
  id: string
  name: string
  color_primary: string
  color_libero: string | null
  is_mine: boolean
}

export interface Player {
  id: string
  team_id: string
  number: number
}

export interface Event {
  id: string
  kind: string
  title: string
  date: string | null
  location: string | null
  team_a_id: string | null
  team_b_id: string | null
  notes: string | null
  /** Videos per status; only in the event list. */
  video_counts?: Record<string, number> | null
}

export interface TeamInput {
  name: string
  color_primary?: string
  color_libero?: string | null
  is_mine?: boolean
}

export interface EventInput {
  kind: string
  title: string
  date?: string | null
  location?: string | null
  team_a_id?: string | null
  team_b_id?: string | null
  notes?: string | null
}

export const teamsApi = {
  list: () => request<Team[]>('/teams'),
  create: (data: TeamInput) => request<Team>('/teams', { method: 'POST', body: JSON.stringify(data) }),
  update: (id: string, data: Partial<TeamInput>) =>
    request<Team>(`/teams/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  remove: (id: string) => request<void>(`/teams/${id}`, { method: 'DELETE' }),
}

export const playersApi = {
  list: (teamId: string) => request<Player[]>(`/teams/${teamId}/players`),
  create: (teamId: string, number: number) =>
    request<Player>(`/teams/${teamId}/players`, { method: 'POST', body: JSON.stringify({ number }) }),
  remove: (id: string) => request<void>(`/players/${id}`, { method: 'DELETE' }),
}

export const eventsApi = {
  list: (params: { kind?: string; q?: string } = {}) => {
    const query = new URLSearchParams()
    if (params.kind) query.set('kind', params.kind)
    if (params.q) query.set('q', params.q)
    const qs = query.toString()
    return request<Event[]>(`/events${qs ? `?${qs}` : ''}`)
  },
  get: (id: string) => request<Event>(`/events/${id}`),
  create: (data: EventInput) => request<Event>('/events', { method: 'POST', body: JSON.stringify(data) }),
  update: (id: string, data: Partial<EventInput>) =>
    request<Event>(`/events/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  remove: (id: string) => request<void>(`/events/${id}`, { method: 'DELETE' }),
  /** The demo event, made on the first call. */
  demo: () => request<Event>('/demo', { method: 'POST' }),
}

export interface Video {
  id: string
  event_id: string
  order_index: number
  original_filename: string
  status: string
  duration_s: number | null
  fps: number | null
  width: number | null
  height: number | null
  codec: string | null
  size_bytes: number | null
  media_deleted: boolean
  /** Frames from which the teams stand on swapped halves. */
  side_switches?: number[] | null
}

export interface Job {
  id: string
  video_id: string
  kind: string
  preset: string | null
  status: string
  progress: number
  stage: string | null
  error: string | null
  event_id?: string | null
  event_title?: string | null
  video_name?: string | null
}

function uploadVideo(
  eventId: string,
  file: File,
  onProgress: (pct: number) => void,
  signal?: AbortSignal,
): Promise<Video> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${BASE}/events/${eventId}/videos`)
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onProgress((event.loaded / event.total) * 100)
      }
    }
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(JSON.parse(xhr.responseText) as Video)
      } else {
        reject(apiError(xhr.status, xhr.responseText))
      }
    }
    xhr.onerror = () => reject(apiError(0))
    xhr.onabort = () => reject(new ApiError(0, 'upload cancelled'))
    signal?.addEventListener('abort', () => xhr.abort())
    const form = new FormData()
    form.append('file', file)
    xhr.send(form)
  })
}

export interface CloudStatus {
  installed: boolean
  configured: boolean
  ready: boolean
  problem: 'sdk_missing' | 'token_missing' | 'not_deployed' | 'outdated' | null
  gpu: string
}

export interface CloudEstimate {
  gpu: string
  frames: number
  passes: string[]
  fps: Record<string, number>
  measured: boolean
  gpu_minutes: number
  upload_minutes: number
  total_minutes: number
  cost_usd: number
}

export const videosApi = {
  list: (eventId: string) => request<Video[]>(`/events/${eventId}/videos`),
  get: (id: string) => request<Video>(`/videos/${id}`),
  update: (id: string, order_index: number) =>
    request<Video>(`/videos/${id}`, { method: 'PATCH', body: JSON.stringify({ order_index }) }),
  setSideSwitches: (id: string, frames: number[]) =>
    request<Video>(`/videos/${id}/side-switches`, {
      method: 'PUT',
      body: JSON.stringify({ frames }),
    }),
  remove: (id: string) => request<void>(`/videos/${id}`, { method: 'DELETE' }),
  deleteMedia: (id: string) => request<Video>(`/videos/${id}/media`, { method: 'DELETE' }),
  process: (id: string, preset: string) =>
    request<{ queued: boolean }>(`/videos/${id}/process`, {
      method: 'POST',
      body: JSON.stringify({ preset }),
    }),
  findBall: (id: string, preset: string) =>
    request<{ queued: boolean }>(`/videos/${id}/ball`, {
      method: 'POST',
      body: JSON.stringify({ preset }),
    }),
  cloudEstimate: (id: string) =>
    request<{ status: CloudStatus; estimate: CloudEstimate }>(`/videos/${id}/cloud-estimate`),
  upload: uploadVideo,
}

export interface PreflightWarning {
  code: 'camera_moved' | 'dark' | 'poor_calibration' | 'no_near_team'
  /** Part of the video with the problem (0–1) and where it shows first. */
  share?: number
  at_s?: number
  error_cm?: number
}

export interface PreflightVideo {
  video_id: string
  name: string
  processed: boolean
  /** Why it cannot be started now; null when it can. */
  reason:
    | 'preparing'
    | 'unreadable'
    | 'media_deleted'
    | 'already_processing'
    | 'not_calibrated'
    | 'other_view'
    | null
  /** Calibration of another file that fits this one too; null when it has its own. */
  calibration: {
    video_id: string
    video_name: string
    frame_idx: number
    near_side_team_id: string | null
  } | null
  warnings: PreflightWarning[]
  needed_bytes: number
}

export interface DiskSpace {
  free_bytes: number
  reserve_bytes: number
  /** Windows disk that limits the space inside WSL. */
  drive: string | null
}

export interface Preflight {
  disk: DiskSpace
  teams_missing: boolean
  videos: PreflightVideo[]
}

export interface ProcessItem {
  video_id: string
  calibration: { video_id: string; frame_idx: number; near_side_team_id: string | null } | null
}

export const processingApi = {
  check: (eventId: string, videoId?: string) =>
    request<Preflight>(
      `/events/${eventId}/preflight${videoId ? `?video_id=${encodeURIComponent(videoId)}` : ''}`,
    ),
  start: (eventId: string, preset: string, videos: ProcessItem[]) =>
    request<{ queued: number }>(`/events/${eventId}/process`, {
      method: 'POST',
      body: JSON.stringify({ preset, videos }),
    }),
}

const EXPORT_PATHS = { xlsx: 'export.xlsx', pdf: 'report.pdf' }

/** Save the event as an Excel workbook or as the PDF report, named after the event. */
export async function downloadExport(
  event: Pick<Event, 'id' | 'title'>,
  format: keyof typeof EXPORT_PATHS,
): Promise<void> {
  const response = await send(`/events/${event.id}/${EXPORT_PATHS[format]}`)
  if (!response.ok) {
    throw apiError(response.status, await response.text())
  }
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${event.title}.${format}`
  anchor.click()
  URL.revokeObjectURL(url)
}

export const storageApi = {
  disk: () => request<DiskSpace>('/disk'),
  usage: () =>
    request<{ total_bytes: number; events: { event_id: string; title: string; size_bytes: number; videos: number }[] }>(
      '/settings/storage',
    ),
}

export const jobsApi = {
  list: (status?: string) =>
    request<Job[]>(`/jobs${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  cancel: (id: string) => request<Job>(`/jobs/${id}/cancel`, { method: 'POST' }),
  remove: (id: string) => request<void>(`/jobs/${id}`, { method: 'DELETE' }),
  clearFinished: () => request<{ removed: number }>('/jobs/clear-finished', { method: 'POST' }),
  retry: (id: string) => request<Job>(`/jobs/${id}/retry`, { method: 'POST' }),
}

export type ExportOverlay = 'boxes' | 'skeletons' | 'both' | 'none'
export type ExportResolution = 'source' | '720' | '480'

export interface ExportRequest {
  overlay: ExportOverlay
  labels: boolean
  minimap: boolean
  all_people?: boolean
  ball?: boolean
  resolution: ExportResolution
  rally_id?: string | null
  from_s?: number | null
  to_s?: number | null
}

export interface VideoExport {
  id: string
  video_id: string
  status: string
  progress: number
  stage: string | null
  error: string | null
  created_at: string
  overlay: ExportOverlay | null
  labels: boolean | null
  minimap: boolean | null
  resolution: ExportResolution | null
  rally_id: string | null
  from_s: number
  to_s: number | null
  size_bytes: number | null
}

export const exportsApi = {
  list: (videoId: string) => request<VideoExport[]>(`/videos/${videoId}/exports`),
  create: (videoId: string, body: ExportRequest) =>
    request<VideoExport>(`/videos/${videoId}/exports`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  downloadUrl: (jobId: string) => `${BASE}/exports/${jobId}/download`,
}

export const settingsApi = {
  get: () => request<Record<string, unknown>>('/settings'),
  put: (values: Record<string, unknown>) =>
    request<Record<string, unknown>>('/settings', { method: 'PUT', body: JSON.stringify(values) }),
}

export interface Backup {
  id: string
  created_at: string
  /** `before_restore`: saved by the app itself just before a restore. */
  reason: 'manual' | 'before_restore'
  events: number
  videos: number
  teams: number
  size_bytes: number
}

export const backupsApi = {
  list: () => request<Backup[]>('/backups'),
  create: () => request<Backup>('/backups', { method: 'POST' }),
  upload: async (file: File): Promise<Backup> => {
    const form = new FormData()
    form.append('file', file)
    // Without `request`: the browser itself must set the multipart header.
    const response = await send('/backups/upload', { method: 'POST', body: form })
    if (!response.ok) {
      throw apiError(response.status, await response.text())
    }
    return response.json() as Promise<Backup>
  },
  restore: (id: string) =>
    request<{ saved_as: string }>(`/backups/${id}/restore`, { method: 'POST' }),
  remove: (id: string) => request<void>(`/backups/${id}`, { method: 'DELETE' }),
  downloadUrl: (id: string) => `${BASE}/backups/${id}/download`,
}

export interface CalibrationQuality {
  // Valid for straightened pixels: use projectPoint() with the lens.
  homography: number[][]
  lens: Lens | null
  reprojection_error_px: number
  // Expected position error on the floor; null with 4 points (nothing to check against).
  error_cm: number | null
  point_errors: Record<string, { error_cm: number; used: boolean }>
}

export interface Calibration extends CalibrationQuality {
  video_id: string
  frame_idx: number
  points: Record<string, [number, number]>
  visible_polygon: number[][]
  near_side_team_id: string | null
}

export interface CalibrationPreview extends CalibrationQuality {
  visible_polygon: number[][]
  lines: number[][][]
}

export interface CalibrationInput {
  frame_idx: number
  points: Record<string, [number, number]>
  width: number
  height: number
  near_side_team_id?: string | null
}

// [track_id, x1, y1, x2, y2, interpolated (0 seen, 1 filled gap, 2 estimated: player hidden,
// last pose moved along), keypoints (34 ints, -1 = hidden; only with kp)]
export type OverlayBox = [string, number, number, number, number, number?, (number[] | null)?]

// Display info per track: label = jersey number, else slot (e.g. "A3"), else "#<raw no>".
export interface TrackDisplay {
  label: string
  identity?: string | null
  number?: number | null
  team_id?: string | null
  track_no?: number | null
  /** False for people judged off the court (bench, spectators). */
  player?: boolean
}

export interface OverlayFrame {
  fps: number
  frames: [number, OverlayBox[]][]
  tracks: Record<string, TrackDisplay>
  // [frame_idx, x_px, y_px, interpolated 0/1]; missing on old servers.
  ball?: [number, number, number, number][]
}

export interface PositionsFrame {
  fps: number
  frames: [number, [string, number, number][]][]
  tracks?: Record<string, TrackDisplay>
}

export interface Rally {
  id: string
  video_id: string
  frame_start: number
  frame_end: number
  source: string
  serving_team_id: string | null
  ball?: BallHint | null
  serving_source?: string | null
  point_team_id?: string | null
  point_source?: string | null
  set_start?: boolean | null
}

export interface RallyUpdate {
  frame_start?: number
  frame_end?: number
  point_team_id?: string | null
  serving_team_id?: string | null
  set_start?: boolean | null
}

/** Score around one rally (SPEC §5.8a); index 0 = team A, 1 = team B. */
export interface RallyScore {
  id: string
  video_id: string
  video: string
  fps: number
  frame_start: number
  frame_end: number
  source: string
  point_team_id: string | null
  point_source: string | null
  set_start: boolean | null
  set_no: number | null
  points_before?: [number, number]
  points_after?: [number, number]
  sets_before?: [number, number]
  sets_after?: [number, number]
  serving_team_id: string | null
  serving_source: string | null
  server_number?: number | null
  rotation?: [number, number]
  set_ended?: boolean
  ball?: BallHint | null
}

/** Points of a team in one of its six rotations. */
export interface RotationRow {
  /** Rotations since the set started; missing in the total over sets. */
  rotation?: number
  /** Jersey number per zone "1"–"6"; null without a lineup. */
  zones: Record<string, number | null> | null
  won: number
  lost: number
  serve_won: number
  serve_lost: number
  receive_won: number
  receive_lost: number
}

export interface TeamRotations {
  team_id: string
  sets: { set_no: number; missing_points: number; unknown_serve: boolean; rows: RotationRow[] }[]
  /** Sets added up by the player in zone 1; null unless every set has its lineup. */
  total: RotationRow[] | null
}

export interface EventScore {
  event_id: string
  team_a_id: string | null
  team_b_id: string | null
  needs_teams?: boolean
  rallies: RallyScore[]
  sets: { set_no: number; points: [number, number]; winner_team_id: string | null; finished: boolean }[]
  sets_won: [number, number]
  rotations?: TeamRotations[]
}

export const scoreApi = {
  event: (eventId: string) => request<EventScore>(`/events/${eventId}/score`),
}


/** What the ball pass says about a rally (a hint; see SPEC §5.8). */
export interface BallHint {
  start_frame: number
  end_frame: number
  coverage: number
  confidence: 'high' | 'low'
  landing_x_m: number | null
  landing_y_m: number | null
  landing: 'in' | 'out' | null
  landing_side: 0 | 1 | null
  winner_team_id: string | null
  /** How the rally ended, from the flight of the ball; missing in older runs. */
  result?: 'in' | 'out' | 'block_out' | 'touch_out' | 'net' | null
  /** What names the winner: where the ball fell, who served next, or both. */
  winner_by?: 'landing' | 'next_serve' | 'both' | null
}

export const overlayApi = {
  get: (videoId: string, from_s: number, to_s: number, keypoints = false, allPeople = false) =>
    request<OverlayFrame>(
      `/videos/${videoId}/overlay?from_s=${from_s}&to_s=${to_s}${keypoints ? '&kp=true' : ''}` +
        (allPeople ? '&all_people=true' : ''),
    ),
}

export const positionsApi = {
  get: (videoId: string, from_s: number, to_s: number, allPeople = false) =>
    request<PositionsFrame>(
      `/videos/${videoId}/positions?from_s=${from_s}&to_s=${to_s}` +
        (allPeople ? '&all_people=true' : ''),
    ),
}

export interface PlayerStats {
  key: string
  label: string
  team_id: string | null
  number: number | null
  sources: { video_id: string; track_ids: string[] }[]
  visible_s: number
  /** Part of visible_s that is a guess; null in results from before it was kept. */
  estimated_s?: number | null
  distance_m: number
  distance_per_min: number
  avg_speed_mps: number
  max_speed_mps: number
  sprints: number
  zones_pct: Record<number, number>
  videos?: number
}

/** One set or one rally of an event; empty = everything. */
export interface StatsScope {
  set_no?: number
  rally_id?: string
}

function scopeQuery(scope: StatsScope, start: '?' | '&'): string {
  const query = new URLSearchParams()
  if (scope.set_no) query.set('set_no', String(scope.set_no))
  if (scope.rally_id) query.set('rally_id', scope.rally_id)
  const text = query.toString()
  return text && start + text
}

export const statsApi = {
  event: (eventId: string, scope: StatsScope = {}) =>
    request<{ event_id: string; videos: number; players: Record<string, PlayerStats> }>(
      `/events/${eventId}/stats${scopeQuery(scope, '?')}`,
    ),
}

export interface TrackInfo {
  id: string
  track_no: number
  frame_from: number
  frame_to: number
  hidden: boolean
  team_id: string | null
  team_confidence: number | null
  player_id: string | null
  number: number | null
  identity?: string | null
  label?: string
}

export interface TrackEdit {
  id: string
  op: 'assign' | 'merge' | 'split' | 'delete' | 'restore' | 'identity'
  payload: Record<string, unknown>
}

export const tracksApi = {
  // Edits that can still be undone, oldest first.
  edits: (videoId: string) => request<TrackEdit[]>(`/videos/${videoId}/track-edits`),
  undoLast: (videoId: string) =>
    request<TrackEdit>(`/videos/${videoId}/track-edits/undo-last`, { method: 'POST' }),
  undo: (editId: string) => request<TrackEdit>(`/track-edits/${editId}/undo`, { method: 'POST' }),
  list: (videoId: string) => request<TrackInfo[]>(`/videos/${videoId}/tracks`),
  assign: (videoId: string, trackNo: number, teamId: string, number: number) =>
    request<{ op: string; track_no: number; player_id: string }>(`/videos/${videoId}/track-edits`, {
      method: 'POST',
      body: JSON.stringify({ op: 'assign', payload: { track_no: trackNo, team_id: teamId, number } }),
    }),
  merge: (videoId: string, trackNos: number[]) =>
    request<{ id: string; op: string }>(`/videos/${videoId}/track-edits`, {
      method: 'POST',
      body: JSON.stringify({ op: 'merge', payload: { track_nos: trackNos } }),
    }),
  split: (videoId: string, trackNo: number, frameIdx: number) =>
    request<{ id: string; op: string }>(`/videos/${videoId}/track-edits`, {
      method: 'POST',
      body: JSON.stringify({ op: 'split', payload: { track_no: trackNo, frame_idx: frameIdx } }),
    }),
  delete: (videoId: string, trackNo: number) =>
    request<{ id: string; op: string }>(`/videos/${videoId}/track-edits`, {
      method: 'POST',
      body: JSON.stringify({ op: 'delete', payload: { track_no: trackNo } }),
    }),
  restore: (videoId: string, trackNo: number) =>
    request<{ id: string; op: string }>(`/videos/${videoId}/track-edits`, {
      method: 'POST',
      body: JSON.stringify({ op: 'restore', payload: { track_no: trackNo } }),
    }),
  // Number for every track of a slot; fromFrame = substitution from that frame on.
  assignSlot: (videoId: string, identity: string, teamId: string, number: number, fromFrame?: number) =>
    request<{ op: string; track_nos: number[] }>(`/videos/${videoId}/track-edits`, {
      method: 'POST',
      body: JSON.stringify({
        op: 'assign_slot',
        payload: { identity, team_id: teamId, number, ...(fromFrame != null ? { from_frame: fromFrame } : {}) },
      }),
    }),
  setIdentity: (videoId: string, trackNo: number, identity: string) =>
    request<{ id: string; op: string }>(`/videos/${videoId}/track-edits`, {
      method: 'POST',
      body: JSON.stringify({ op: 'identity', payload: { track_no: trackNo, identity } }),
    }),
}

export interface ComparePlayer {
  key: string
  label: string
  number: number | null
  team_id: string | null
  avg_distance_per_min: number
  max_speed_mps: number
  sprints: number
  zones_pct: Record<string, number>
  per_event: Record<string, { distance_per_min: number }>
}

export const compareApi = {
  get: (eventIds: string[]) =>
    request<{ events: { id: string; title: string }[]; players: ComparePlayer[] }>(
      `/compare${eventIds.length ? `?${eventIds.map((id) => `event_ids=${encodeURIComponent(id)}`).join('&')}` : ''}`,
    ),
}

export const heatmapApi = {
  // One player of the event stats, over all videos of the event.
  get: (eventId: string, key: string, scope: StatsScope = {}) =>
    request<{ heatmap: number[][] }>(
      `/events/${eventId}/heatmap?key=${encodeURIComponent(key)}${scopeQuery(scope, '&')}`,
    ),
}

export const ralliesApi = {
  list: (videoId: string) => request<Rally[]>(`/videos/${videoId}/rallies`),
  create: (videoId: string, frame_start: number, frame_end: number, point_team_id?: string) =>
    request<Rally>(`/videos/${videoId}/rallies`, {
      method: 'POST',
      body: JSON.stringify({ frame_start, frame_end, point_team_id }),
    }),
  update: (rallyId: string, data: RallyUpdate) =>
    request<Rally>(`/rallies/${rallyId}`, { method: 'PATCH', body: JSON.stringify(data) }),
  remove: (rallyId: string) => request<void>(`/rallies/${rallyId}`, { method: 'DELETE' }),
}

/** Why the program asks about a rally (SPEC §5.9g). */
export type DoubtReason = 'no_winner' | 'conflict' | 'winner' | 'action'

export interface DoubtfulRally {
  id: string
  /** Number in the event, from 1. */
  no: number
  video_id: string
  fps: number
  frame_start: number
  frame_end: number
  set_no: number
  points_before: [number, number]
  /** Who the program thinks won. */
  point_team_id: string | null
  winner_by: 'landing' | 'next_serve' | 'both' | null
  result: 'in' | 'out' | 'block_out' | 'touch_out' | 'net' | null
  reasons: DoubtReason[]
}

export interface EventReview {
  event_id: string
  team_a_id: string | null
  team_b_id: string | null
  needs_teams: boolean
  rallies: number
  reviewed: number
  doubtful: DoubtfulRally[]
}

export type RallyAnswer =
  | { verdict: 'point'; point_team_id: string; actions_checked?: boolean }
  | { verdict: 'no_point' | 'not_rally' }

export const reviewApi = {
  event: (eventId: string) => request<EventReview>(`/events/${eventId}/review`),
  answer: (rallyId: string, data: RallyAnswer) =>
    request<unknown>(`/rallies/${rallyId}/review`, { method: 'PUT', body: JSON.stringify(data) }),
  takeBack: (rallyId: string) =>
    request<void>(`/rallies/${rallyId}/review`, { method: 'DELETE' }),
}

/** A place where a point may have been lost or counted wrongly (SPEC §5.8d). */
export interface ScorePlace {
  id: string
  /** 'missed': a pause with room for a rally; the others are about a found rally. */
  kind: 'missed' | 'no_winner' | 'long' | 'winner' | 'extra'
  level: 'high' | 'medium' | 'low'
  reasons: string[]
  points_before: [number, number]
  video_id: string
  fps: number
  media_deleted: boolean
  frame_start: number
  frame_end: number
  rally_id: string | null
  /** The rally itself, or the one before the pause; null at the start of a set. */
  rally_no: number | null
  /** Who probably won it; for 'winner' and 'extra' who has the point now. */
  team_id: string | null
  /** Where in the pause the program noticed something. */
  found: { frame_start: number; frame_end: number } | null
}

export interface SetCheck {
  set_no: number
  real: [number, number]
  counted: [number, number]
  missing: [number, number]
  surplus: [number, number]
  places: ScorePlace[]
}

export interface ScoreCheck {
  event_id: string
  team_a_id: string | null
  team_b_id: string | null
  needs_teams: boolean
  rallies: number
  real: [number, number][]
  sets: SetCheck[]
  /** The counted score starts its sets at other rallies than the real one. */
  borders_differ: boolean
  set_starts: { rally_no: number; video_id: string; start_s: number }[]
}

export const scoreCheckApi = {
  event: (eventId: string) => request<ScoreCheck>(`/events/${eventId}/score-check`),
  save: (eventId: string, sets: [number, number][]) =>
    request<ScoreCheck>(`/events/${eventId}/score-check`, {
      method: 'PUT',
      body: JSON.stringify({ sets }),
    }),
  moveSets: (eventId: string) =>
    request<ScoreCheck>(`/events/${eventId}/score-check/set-starts`, { method: 'POST' }),
}

/** In the order of the keys 1–9. */
export const ACTION_KINDS = [
  'serve',
  'reception',
  'attack',
  'block',
  'ace',
  'error',
  'set',
  'tip',
  'dig',
] as const
/** `over`: a ball simply played over the net; `none`: the program saw an action that was none. */
export type ActionKind = (typeof ACTION_KINDS)[number] | 'over' | 'none'

/** Below this confidence an action found by the program is not sure. */
export const UNSURE = 0.6

/** What a player did at a moment of the video: found by the program or tagged by hand. */
export interface ActionTag {
  id: string
  video_id: string
  frame_idx: number
  kind: ActionKind
  team_id: string
  /** Null: only the team is known. */
  number: number | null
  source?: 'manual' | 'auto'
  /** How sure the program is, 0 to 1 (auto only). */
  confidence?: number | null
  /** Where the ball was touched, in metres, and how fast it left (auto only). */
  x_m?: number | null
  y_m?: number | null
  z_m?: number | null
  speed_mps?: number | null
}

export type NewAction = Pick<ActionTag, 'frame_idx' | 'kind' | 'team_id' | 'number'>

export interface PlayerActions {
  team_id: string
  number: number | null
  /** Aces included. */
  serves: number
  aces: number
  receptions: number
  sets: number
  digs: number
  /** Tips included. */
  attacks: number
  tips: number
  attack_points: number
  blocks: number
  block_points: number
  errors: number
  points: number
}

export interface EventActions {
  event_id: string
  players: PlayerActions[]
  /** Rallies that end with an attack or block but have no winner entered. */
  unknown_points: number
  /** Actions found by the program that nobody has checked. */
  auto: number
}

export const actionsApi = {
  list: (videoId: string) => request<ActionTag[]>(`/videos/${videoId}/actions`),
  create: (videoId: string, data: NewAction) =>
    request<ActionTag>(`/videos/${videoId}/actions`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  remove: (id: string) => request<void>(`/actions/${id}`, { method: 'DELETE' }),
  event: (eventId: string, scope: StatsScope = {}) =>
    request<EventActions>(`/events/${eventId}/actions${scopeQuery(scope, '?')}`),
}

/** Metres, turned so that the team plays from the lower half (y < 9) upwards. */
export interface CourtPlace {
  x_m: number
  y_m: number
}

interface TouchMoment {
  id: string
  video_id: string
  rally_id: string
  t_s: number
  team_id: string
  number: number | null
  source: 'manual' | 'auto'
  confidence: number | null
  /** Null: tagged by hand where the program saw no touch. */
  from: CourtPlace | null
  to: CourtPlace | null
}

export interface Shot extends TouchMoment {
  kind: 'serve' | 'ace' | 'attack' | 'tip'
  result: 'point' | 'error' | 'blocked' | 'played'
  /** Zone of the other team where the ball was touched or came down. */
  zone: number | null
  speed_mps: number | null
  /** First attack after the other team's serve, or a later one; null: not known, or a serve. */
  phase: 'reception' | 'counter' | null
  /** How good the reception before it was. */
  pass_quality: 0 | 1 | 2 | 3 | null
  /** Who set the ball; null: no set was seen. */
  setter: { number: number | null } | null
}

export interface Reception extends TouchMoment {
  /** 3 perfect, 2 good, 1 poor, 0 lost, null: what came next was not seen. */
  quality: 0 | 1 | 2 | 3 | null
}

export interface EventShots {
  event_id: string
  shots: Shot[]
  receptions: Reception[]
  /** Where a perfect reception goes, and how far off is still perfect or good. */
  target: CourtPlace & { perfect_m: number; good_m: number }
}

export const shotsApi = {
  event: (eventId: string, scope: StatsScope = {}) =>
    request<EventShots>(`/events/${eventId}/shots${scopeQuery(scope, '?')}`),
}

/** A rally with the known players of both teams, by team id. */
export interface CourtRally {
  id: string
  video_id: string
  t_s: number
  set_no: number
  points_after: [number, number]
  point_team_id: string | null
  /** Nobody won it, by the owner's word. */
  replayed: boolean
  /** `full`: all six are known, so everybody else was off the court. */
  lineups: Record<string, { numbers: number[]; full: boolean }>
}

export const onCourtApi = {
  event: (eventId: string) =>
    request<{ event_id: string; teams: (string | null)[]; rallies: CourtRally[] }>(
      `/events/${eventId}/on-court`,
    ),
}

/** What the other team did to send the ball over; null: not seen. */
export type IncomingHit = { kind: ActionKind; team_id: string; number: number | null } | null

interface DefenceMoment {
  id: string
  video_id: string
  rally_id: string
  t_s: number
  /** The team that defended. */
  team_id: string
  at: CourtPlace
  hit: IncomingHit
}

/** A ball that came down on the half of the team that lost the rally. */
export interface Fall extends DefenceMoment {
  /** Of the closest player; null: nobody was seen, or without a number. */
  number: number | null
  /** Nobody of the team touched it, it came off the team's block, or was touched and lost. */
  how: 'untouched' | 'block' | 'touched'
  /** False: the ball was lost from sight before the floor, so the place is estimated. */
  seen: boolean
  /** The team at that moment, closest first. */
  players: { number: number | null; label: string; at: CourtPlace; away_m: number }[]
}

/** A ball from the other team that was played on; the number is that of the first touch. */
export interface Held extends DefenceMoment {
  number: number | null
}

export interface EventDefence {
  event_id: string
  falls: Fall[]
  held: Held[]
  /** Within this distance a player could have reached the ball. */
  near_m: number
}

export const defenceApi = {
  event: (eventId: string, scope: StatsScope = {}) =>
    request<EventDefence>(`/events/${eventId}/defence${scopeQuery(scope, '?')}`),
}

/** One estimate and where in the videos it was made; the error is one standard deviation. */
export interface MeasuredMoment {
  video_id: string
  t_s: number
  value: number
  error: number
}

export interface Measured {
  count: number
  average: number
  /** Best first. */
  moments: MeasuredMoment[]
}

export interface PlayerMeasures {
  key: string
  team_id: string | null
  number: number | null
  label: string
  /** Metres the hips rose above standing; null: no jump was measured. */
  jumps: Measured | null
  /** Metres per second at the hand. */
  serves: Measured | null
}

export interface EventMeasures {
  event_id: string
  players: Record<string, PlayerMeasures>
  /** Videos processed before jumps and serves were measured. */
  outdated: string[]
}

export const measuresApi = {
  event: (eventId: string, scope: StatsScope = {}) =>
    request<EventMeasures>(`/events/${eventId}/measures${scopeQuery(scope, '?')}`),
}

/** A comment of the owner on a moment of a video. */
export interface Note {
  id: string
  video_id: string
  video: string
  fps: number
  frame_idx: number
  text: string
  /** The rally it belongs to; null = between rallies. */
  rally_id: string | null
  rally_no: number | null
}

export const notesApi = {
  event: (eventId: string) => request<Note[]>(`/events/${eventId}/notes`),
  create: (videoId: string, frame_idx: number, text: string) =>
    request<{ id: string }>(`/videos/${videoId}/notes`, {
      method: 'POST',
      body: JSON.stringify({ frame_idx, text }),
    }),
  update: (id: string, text: string) =>
    request<{ id: string }>(`/notes/${id}`, { method: 'PATCH', body: JSON.stringify({ text }) }),
  remove: (id: string) => request<void>(`/notes/${id}`, { method: 'DELETE' }),
}

export type HighlightReason =
  | 'long'
  | 'defence'
  | 'ace'
  | 'attack'
  | 'tip'
  | 'block'
  | 'set_end'
  | 'tight'

/** What a reel can be cut from by itself: rated rallies and every action. */
export interface Highlights {
  rallies: { id: string; score: number; length_s: number; reasons: HighlightReason[] }[]
  actions: (ActionTag & {
    rally_id: string | null
    /** It brought the point. */
    won: boolean
  })[]
}

export interface ReelRequest {
  rally_ids: string[]
  note_ids: string[]
  action_ids: string[]
  captions: boolean
  overlay: ExportOverlay
  labels: boolean
  minimap: boolean
  ball: boolean
  resolution: ExportResolution
}

/** One MP4 of selected rallies and moments; downloaded and removed like an export. */
export interface Reel {
  id: string
  status: string
  progress: number
  stage: string | null
  error: string | null
  created_at: string
  clips: number
  duration_s: number
  size_bytes: number | null
}

export const reelsApi = {
  highlights: (eventId: string) => request<Highlights>(`/events/${eventId}/highlights`),
  list: (eventId: string) => request<Reel[]>(`/events/${eventId}/reels`),
  create: (eventId: string, body: ReelRequest) =>
    request<Reel>(`/events/${eventId}/reels`, { method: 'POST', body: JSON.stringify(body) }),
}

export interface ProfileEvent {
  event_id: string
  title: string
  date: string | null
  kind: string
  opponent: string | null
  /** Null: only tagged, never recognised in the video. */
  stats: Pick<
    PlayerStats,
    | 'visible_s'
    | 'estimated_s'
    | 'distance_m'
    | 'distance_per_min'
    | 'avg_speed_mps'
    | 'max_speed_mps'
    | 'sprints'
    | 'zones_pct'
  > | null
  /** Computed by an older version: its distance and speed cannot be compared. */
  outdated: boolean
  /** Null: nobody's actions were tagged in this event. */
  actions: Omit<PlayerActions, 'team_id' | 'number'> | null
}

export const profileApi = {
  get: (teamId: string, number: number) =>
    request<{ team_id: string; team: string; number: number; events: ProfileEvent[] }>(
      `/teams/${teamId}/numbers/${number}/profile`,
    ),
}

/** Rallies won, out of those with a known server and winner. */
export interface Won {
  won: number
  of: number
}

export interface ScoutEvent {
  event_id: string
  title: string
  date: string | null
  kind: string
  opponent: string | null
  shots: Shot[]
  receptions: Reception[]
  serve: Won
  receive: Won
}

export const scoutApi = {
  /** How a team plays, event by event, newest first. */
  team: (teamId: string) =>
    request<{ team_id: string; team: string; events: ScoutEvent[] }>(`/teams/${teamId}/scout`),
}

export const calibrationApi = {
  get: (videoId: string) => request<Calibration>(`/videos/${videoId}/calibration`),
  preview: (videoId: string, data: CalibrationInput) =>
    request<CalibrationPreview>(`/videos/${videoId}/calibration/preview`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  // Looks for the painted lines; takes several seconds and stores nothing.
  suggest: (
    videoId: string,
    data: { frame_idx: number; points: Record<string, [number, number]> },
  ) =>
    request<{ found: boolean; points: Record<string, [number, number]> }>(
      `/videos/${videoId}/calibration/suggest`,
      { method: 'POST', body: JSON.stringify(data) },
    ),
  save: (videoId: string, data: CalibrationInput) =>
    request<Calibration>(`/videos/${videoId}/calibration`, {
      method: 'PUT',
      body: JSON.stringify(data),
    }),
  copyFrom: (videoId: string, otherVideoId: string) =>
    request<Calibration>(`/videos/${videoId}/calibration/copy-from/${otherVideoId}`, {
      method: 'POST',
    }),
}

export interface PlayerAnchor {
  id: string
  frame_idx: number
  x_px: number
  y_px: number
  x_m: number | null
  y_m: number | null
  side: 'near' | 'far'
  team_id: string | null
  number: number | null
  libero: boolean
  zone: number | null
}

export interface PlayerAnchorInput {
  x_px: number
  y_px: number
  // null = team of the side of the net the click is on.
  team_id: string | null
  number: number | null
  libero: boolean
}

/** A player found on a frame (feet in picture pixels); `sure` = the number was read often. */
export interface StarterSuggestion {
  x_px: number
  y_px: number
  side: 'near' | 'far'
  number: number | null
  sure: boolean
}

export interface Starters {
  status: 'none' | 'queued' | 'running' | 'ready' | 'failed'
  progress: number
  stage: string | null
  error: string | null
  players: StarterSuggestion[]
  // Team id → numbers from earlier lineups, the latest first.
  known_numbers: Record<string, number[]>
}

export const startersApi = {
  get: (videoId: string, frameIdx: number) =>
    request<Starters>(`/videos/${videoId}/anchors/${frameIdx}/suggestions`),
  find: (videoId: string, frameIdx: number) =>
    request<Starters>(`/videos/${videoId}/anchors/${frameIdx}/suggestions`, { method: 'POST' }),
}

export const anchorsApi = {
  list: (videoId: string) => request<PlayerAnchor[]>(`/videos/${videoId}/anchors`),
  save: (videoId: string, frameIdx: number, anchors: PlayerAnchorInput[]) =>
    request<PlayerAnchor[]>(`/videos/${videoId}/anchors/${frameIdx}`, {
      method: 'PUT',
      body: JSON.stringify({ anchors }),
    }),
  remove: (videoId: string, frameIdx: number) =>
    request<void>(`/videos/${videoId}/anchors/${frameIdx}`, { method: 'DELETE' }),
}

export interface Lineup {
  id: string
  video_id: string
  team_id: string
  from_frame: number
  zones: Record<string, number>
  libero: number | null
}

export interface LineupApplied {
  frame: number
  slots: Record<string, { zone: number; number: number }>
  missing_zones: string[]
}

export interface LineupInput {
  team_id: string
  from_frame: number
  zones: Record<string, number | null>
  libero: number | null
  // The lineup being edited (removed when its team or start changed).
  replaces?: string | null
}

export const lineupsApi = {
  list: (videoId: string) => request<Lineup[]>(`/videos/${videoId}/lineups`),
  save: (videoId: string, data: LineupInput) =>
    request<Lineup & { applied: LineupApplied }>(`/videos/${videoId}/lineups`, {
      method: 'POST',
      body: JSON.stringify(data),
    }),
  apply: (id: string) =>
    request<Lineup & { applied: LineupApplied }>(`/lineups/${id}/apply`, { method: 'POST' }),
  remove: (id: string) => request<void>(`/lineups/${id}`, { method: 'DELETE' }),
}
