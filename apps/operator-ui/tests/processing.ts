import { Index, type Recorded } from '../src/data/model'
import { canonical } from '../src/data/validate'
const index = new Index(true)
export function processBatch(events: Recorded[]) {
  for (const event of events) {
    if (!canonical(event, 'benchmark')) throw new Error('Invalid workload record')
    index.add(event)
  }
  const state = index.at(index.duration)
  return {
    assets: Object.keys(state.assets).length,
    retained: [...index.poses.values()].reduce((sum, list) => sum + list.length, 0),
  }
}
export function generate(cursor: number, count: number, assets: number, rate: number): Recorded[] {
  return Array.from({ length: count }, (_, i) => {
    const seq = cursor + i + 1,
      ms = Math.floor((seq / (assets * rate)) * 1000),
      stamp = new Date(1704067200000 + ms).toISOString()
    return {
      schema_version: 1,
      event_id: 'benchmark-' + seq,
      mission_id: 'workload',
      run_id: 'benchmark',
      source_id: 'load',
      source_epoch: 'e',
      source_sequence: seq,
      asset_id: 'asset-' + (seq % assets),
      sim_time_ms: ms,
      captured_at: stamp,
      received_at: stamp,
      type: 'pose',
      cursor: seq,
      backfilled: false,
      payload: {
        position: [-6, 53],
        agl_m: 10 + Math.sin(seq / 10),
        heading_deg: seq % 360,
        origin_height_m: 20,
        uncertainty_m: 1,
        battery_pct: 90,
        speed_mps: 1,
        measurement_time_ms: ms,
        position_source: 'gnss',
      },
    }
  })
}
export function warmSeek() {
  const history = new Index()
  for (let i = 0; i < 100000; i += 500) {
    for (const e of generate(i, 500, 10, 10)) history.add(e)
  }
  history.finalize()
  const samples = []
  for (let i = 0; i < 200; i++) {
    const start = performance.now()
    history.at(((i * 7919) % 100000) * 10)
    samples.push(performance.now() - start)
  }
  return samples.sort((a, b) => a - b)[189]
}
