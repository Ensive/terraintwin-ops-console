export type Point = [number, number]
export type RunState = 'ready' | 'running' | 'holding' | 'returning' | 'completed' | 'aborted'
export type CommandAction = 'start' | 'hold' | 'resume' | 'return_home' | 'abort'
export interface Mission {
  id: string
  name: string
  revision: number
  route: Point[]
  scenario: string
  site_id?: string
  site_hashes?: Record<string, string>
  terrain_version: string
  boundary: Point[]
  length_m: number
  warnings: string[]
  latest_run_id: string | null
}
export interface Run {
  id: string
  mission_id: string
  state: RunState
  last_report_at?: string | null
  control_version: number
  config: Mission & { source_mode?: 'deterministic' | 'ros2' | 'gazebo' }
  sim_time_ms: number
  cursor: number
  scenario_flags: { gnss_degraded: boolean; link_down: boolean }
}
export function sourceName(run?: Run) {
  if (run?.config.source_mode === 'ros2') return 'ROS 2 odometry'
  if (run?.config.source_mode === 'gazebo') return 'Gazebo via ROS 2'
  return 'Deterministic simulator'
}
export interface Media {
  provenance?: string
  id: string
  status: string
  url: string
  thumbnail_url: string
}
export interface Finding {
  captured_at?: string
  source_id?: string
  id: string
  title: string
  description: string
  asset_id: string
  position: Point
  sim_time_ms: number
  status: 'open' | 'reviewed'
  media: Media[]
  provenance: string
}
export interface Command {
  delivery_version: number | null
  expires_at: string
  actor: string
  created_at: string
  idempotency_key: string
  id: string
  status: string
  reason?: string
  action: CommandAction
}
export interface Site {
  id: string
  name: string
  version: string
  attribution?: string
  briefing?: string
  seed?: number
  criteria?: string
  structures?: { name:string; footprint:Point[] }[]
  origin: Point
  bounds: [Point, Point]
  geofence: Point[]
  route: Point[]
  zones: { name: string; polygon: Point[] }[]
  findings: {
    key: string
    title: string
    description: string
    position: Point
    asset_id: string
    image: string
  }[]
  assets: { id: string; name: string; kind: string; role?: string }[]
  grid: {
    east_min: number
    north_min: number
    step_m: number
    rows: number
    cols: number
  }
  roads: Point[][]
  bridge?: [Point, Point]
}
export function timecode(ms: number, hours = false) {
  const s = Math.max(0, Math.floor(ms / 1000))
  const mm = String(Math.floor(s / 60) % 60).padStart(2, '0')
  const ss = String(s % 60).padStart(2, '0')
  return hours || s >= 3600
    ? String(Math.floor(s / 3600)).padStart(2, '0') + ':' + mm + ':' + ss
    : mm + ':' + ss
}
export function distance(meters: number) {
  return meters >= 1000 ? (meters / 1000).toFixed(2) + ' km' : Math.round(meters) + ' m'
}
export function errorText(error: unknown) {
  return error instanceof Error ? error.message : 'Request failed'
}
