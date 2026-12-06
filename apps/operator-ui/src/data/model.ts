export interface Recorded {
  schema_version: 1
  event_id: string
  mission_id: string
  run_id: string
  asset_id: string | null
  source_id: string
  source_epoch: string
  source_sequence: number
  sim_time_ms: number
  captured_at: string
  received_at: string
  cursor: number
  backfilled?: boolean
  type: string
  payload: Record<string, unknown>
}
export interface Asset {
  id: string
  position: [number, number]
  heading: number
  agl: number
  originHeight: number
  speed: number
  uncertainty: number
  battery: number | null
  quality: string
  simTime: number
  ageMs: number
  backfilled: boolean
  series: [number, number][]
}
export interface Entry {
  id: string
  timeMs: number
  type: string
  label: string
  assetId: string | null
}
export interface Frame {
  mode: 'live' | 'replay'
  stream: 'connecting' | 'connected' | 'disconnected' | 'denied'
  timeMs: number
  durationMs: number
  playing: boolean
  speed: number
  assets: Record<string, Asset>
  timeline: Entry[]
  metrics: {
    received: number
    invalid: number
    coalesced: number
    reconnects: number
    cursor: number
    cacheEvents: number
    gaps: number
    sourceJumps: number
    reordered: number
    queuedForDisplay: number
    workerMs: number
  }
  replayRevision?: number
  recordedState?: string
  replayFindingIds?: string[]
  receivedAt?: number
  error: string | null
}
export function emptyFrame(): Frame {
  return {
    mode: 'live',
    stream: 'connecting',
    timeMs: 0,
    durationMs: 0,
    playing: false,
    speed: 1,
    assets: {},
    timeline: [],
    metrics: {
      received: 0,
      invalid: 0,
      coalesced: 0,
      reconnects: 0,
      cursor: 0,
      cacheEvents: 0,
      gaps: 0,
      sourceJumps: 0,
      reordered: 0,
      queuedForDisplay: 0,
      workerMs: 0,
    },
    error: null,
  }
}
function order(a: Recorded, b: Recorded) {
  return a.sim_time_ms - b.sim_time_ms || a.cursor - b.cursor
}
function upperTime(events: Recorded[], ms: number) {
  let low = 0,
    high = events.length
  while (low < high) {
    const mid = (low + high) >>> 1
    if (events[mid].sim_time_ms <= ms) low = mid + 1
    else high = mid
  }
  return low
}
function describe(event: Recorded): Entry {
  const p = event.payload
  const label =
    p.title ??
    p.message ??
    (event.type === 'command_lifecycle'
      ? String(p.action) + ' · ' + p.status
      : event.type === 'gap'
        ? String(p.lost_count) + ' records lost'
        : event.type === 'link_state'
          ? p.connected
            ? 'Edge link restored'
            : 'Edge link unavailable'
          : (p.reason ?? p.quality ?? event.type))
  return {
    id: event.event_id,
    timeMs: event.sim_time_ms,
    type: event.type,
    label: String(label),
    assetId: event.asset_id,
  }
}
// Preserve the altitude extremes of each display bucket, in chronological order.
function series(events: Recorded[], end: number): [number, number][] {
  const samples = events.slice(Math.max(0, end - 120), end)
  const points: [number, number][] = []
  for (let i = 0; i < samples.length; i += 4) {
    const group = samples.slice(i, i + 4)
    let min = group[0],
      max = min
    for (const e of group) {
      if (Number(e.payload.agl_m) < Number(min.payload.agl_m)) min = e
      if (Number(e.payload.agl_m) >= Number(max.payload.agl_m)) max = e
    }
    for (const e of min === max ? [min] : [min, max].sort(order))
      points.push([e.sim_time_ms, Number(e.payload.agl_m)])
  }
  return points
}
export class Index {
  poses = new Map<string, Recorded[]>()
  activity: Recorded[] = []
  diagnostics: Recorded[] = []
  transitions: Recorded[] = []
  duration = 0
  private count = 0
  constructor(readonly live = false) {}
  add(event: Recorded) {
    this.duration = Math.max(this.duration, event.sim_time_ms)
    this.count++
    let list = this.activity,
      cap = 40
    if (this.live && event.type === 'diagnostic') list = this.diagnostics
    if (event.type === 'pose' && event.asset_id) {
      let poses = this.poses.get(event.asset_id)
      if (!poses) {
        if (this.poses.size >= 128) throw new Error('Display asset limit reached')
        poses = []
        this.poses.set(event.asset_id, poses)
      }
      list = poses
      cap = 120
    }
    if (this.live) {
      if (!list.length || order(list[list.length - 1], event) < 0) list.push(event)
      else {
        const pos = list.findIndex((e) => order(e, event) >= 0)
        if (list[pos].cursor === event.cursor) return
        list.splice(pos, 0, event)
      }
      if (list.length > cap) list.shift()
    } else {
      if (this.count > 200000) throw new Error('Replay exceeds the 200,000-event local recording limit')
      list.push(event)
    }
  }
  finalize() {
    this.activity.sort(order)
    this.transitions = this.activity.filter((e) => e.type === 'mission_transition')
    for (const poses of this.poses.values()) poses.sort(order)
  }
  at(ms: number, wallNow?: number): Pick<Frame, 'assets' | 'timeline' | 'recordedState'> {
    const assets: Record<string, Asset> = {}
    for (const [id, poses] of this.poses) {
      const end = upperTime(poses, ms)
      if (!end) continue
      const e = poses[end - 1],
        p = e.payload,
        measured = Number(p.measurement_time_ms)
      const wallAge = wallNow === undefined ? 0 : Math.max(0, wallNow - Date.parse(e.captured_at))
      assets[id] = {
        id,
        position: p.position as [number, number],
        heading: Number(p.heading_deg),
        agl: Number(p.agl_m),
        originHeight: Number(p.origin_height_m),
        speed: Number(p.speed_mps),
        uncertainty: Number(p.uncertainty_m),
        battery: typeof p.battery_pct === 'number' ? p.battery_pct : null,
        quality: String(p.position_source),
        simTime: e.sim_time_ms,
        ageMs: Math.max(ms - measured, wallAge + e.sim_time_ms - measured),
        backfilled: e.backfilled === true,
        series: series(poses, end),
      }
    }
    const activity = this.live ? [...this.activity, ...this.diagnostics].sort(order) : this.activity
    const end = upperTime(activity, ms)
    return {
      assets,
      recordedState: this.live
        ? undefined
        : String(this.transitions[upperTime(this.transitions, ms) - 1]?.payload.state ?? 'ready'),
      timeline: activity
        .slice(Math.max(0, end - 80), end)
        .reverse()
        .map(describe),
    }
  }
}
