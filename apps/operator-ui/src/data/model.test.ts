import { expect, test } from 'vitest'
import { Index, type Recorded } from './model'
import { canonical } from './validate'
export function pose(cursor: number, time: number): Recorded {
  return {
    schema_version: 1,
    run_id: 'r',
    mission_id: 'm',
    source_id: 'edge',
    source_epoch: 'one',
    source_sequence: cursor,
    captured_at: '2026-01-01T00:00:00Z',
    received_at: '2026-01-01T00:00:00Z',
    event_id: String(cursor),
    asset_id: 'a',
    backfilled: false,
    sim_time_ms: time,
    type: 'pose',
    cursor,
    payload: {
      position: [-6, 53],
      heading_deg: 0,
      battery_pct: 95,
      uncertainty_m: 2,
      measurement_time_ms: time,
      agl_m: 18,
      origin_height_m: 20,
      position_source: 'gnss',
      speed_mps: 1,
    },
  }
}
test('schema and scope checked before rendering', () => {
  expect(canonical(pose(1, 10), 'r')).toBe(true)
  expect(canonical(pose(1, 10), 'other')).toBe(false)
  expect(canonical({ ...pose(1, 10), type: 'unknown_variant' }, 'r')).toBe(false)
  expect(canonical({ ...pose(1, 10), payload: {} }, 'r')).toBe(false)
})
test.each(['captured_at', 'received_at'])('validates %s on every recorded event', (field) => {
  expect(canonical({ ...pose(1, 10), [field]: 'invalid date' }, 'r')).toBe(false)
  expect(canonical({ ...pose(1, 10), [field]: '2026-01-01T10:21:42.123456+00:00' }, 'r')).toBe(true)
})
test('late backfill and ties have repeatable historical state', () => {
  const idx = new Index(),
    live = new Index(true)
  for (const [cursor, time] of [
    [1, 10],
    [2, 50],
    [3, 30],
    [4, 50],
  ]) {
    const e = pose(cursor, time)
    e.payload.battery_pct = 100 - cursor
    idx.add(e)
    live.add(e)
  }
  idx.finalize()
  expect(idx.at(50).assets).toEqual(live.at(50).assets)
  expect(idx.at(50).recordedState).toBe('ready')
  expect(idx.at(50).assets.a.battery).toBe(96)
  expect(idx.at(35).assets.a.ageMs).toBe(5)
  const direct = idx.at(50)
  idx.at(0)
  idx.at(30)
  expect(idx.at(50)).toEqual(direct)
})
test('live retention and display series remain bounded', () => {
  const live = new Index(true)
  for (let i = 1; i <= 2000; i++) live.add(pose(i, i * 50))
  expect(live.poses.get('a')).toHaveLength(120)
  expect(live.at(100000).assets.a.series.length).toBeLessThanOrEqual(60)
})

import { SourceSequences } from './sequences'
test('source disorder stays distinct from a new epoch and confirmed loss', () => {
  const tracker = new SourceSequences()
  for (const n of [10, 13, 11, 12]) tracker.track(pose(n, n * 50))
  tracker.track({ ...pose(1, 1000), source_epoch: 'new' })
  expect([tracker.jumps, tracker.reordered]).toEqual([1, 2])
})
import { canUseDownloadedHistory } from './network'
test('offline replay may recover from an unreachable backend, while auth denial stays denied', () => {
  expect(canUseDownloadedHistory({ status: 503 })).toBe(true)
  expect(canUseDownloadedHistory(new TypeError('network'))).toBe(true)
  expect(canUseDownloadedHistory({ status: 403 })).toBe(false)
  expect(canUseDownloadedHistory(new Error('Invalid recording'))).toBe(false)
})

test('recorded loss breaks only the affected trace, from the first missing mission time', () => {
  const idx = new Index()
  for (let i = 1; i <= 8; i++) {
    const e = pose(i, i * 100)
    idx.add(e)
    idx.add({ ...e, asset_id: 'b', cursor: i + 10 })
  }
  idx.add({ ...pose(19, 950), type: 'gap', payload: { start_ms: 425, end_ms: 475, lost_count: 8 } })
  idx.finalize()
  expect(idx.at(400).timeline).toEqual([])
  expect(idx.at(450).timeline[0].label).toBe('edge · a · 425–475 ms · 8 records lost')
  expect(idx.at(450).assets.a.inGap).toBe(true)
  expect(idx.at(450).assets.b.inGap).toBe(false)
  expect(idx.at(800).assets.a.series).toContainEqual([450, null])
  expect(idx.at(800).assets.b.series.some(([, v]) => v === null)).toBe(false)
})
test('new power reports with a frozen fix and old backfill retain measurement age', () => {
  const index = new Index(true)
  const fresh = pose(1, 1000)
  index.add(fresh)
  const report = pose(2, 4500)
  report.payload.position_source = 'last_known'
  report.payload.measurement_time_ms = 1000
  report.captured_at = '2026-01-01T00:00:03.500Z'
  index.add(report)
  index.add({ ...pose(3, 3500), backfilled: true })
  const time = Date.parse(fresh.captured_at)
  expect(index.at(4500, time + 4500).assets.a.ageMs).toBe(4500)
  expect(index.at(4500, time + 9000).assets.a.ageMs).toBe(9000)
})
test('timeline includes the checkpoint reason', () => {
  const idx = new Index(true)
  idx.add({
    ...pose(1, 100),
    type: 'command_lifecycle',
    payload: { action: 'return_home', status: 'rejected', reason: 'GNSS degraded' },
  })
  expect(idx.at(100).timeline[0].label).toBe('return_home · rejected · GNSS degraded')
})
