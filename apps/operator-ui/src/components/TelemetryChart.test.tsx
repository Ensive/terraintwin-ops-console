import { expect, test } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import { Index } from '../data/model'
import { TelemetryChart } from './TelemetryChart'

test('spoken altitude agrees with the latest measured AGL after extrema decimation', () => {
  const idx = new Index()
  for (const [i, agl_m] of [20, 40, 10, 30].entries()) {
    idx.add({
      schema_version: 1,
      event_id: String(i),
      mission_id: 'm',
      run_id: 'r',
      source_id: 's',
      source_epoch: 'e',
      source_sequence: i,
      captured_at: new Date(i).toISOString(),
      received_at: new Date(i).toISOString(),
      sim_time_ms: i,
      cursor: i + 1,
      type: 'pose',
      asset_id: 'air',
      payload: { measurement_time_ms: i, agl_m },
    })
  }
  idx.finalize()
  const air = idx.at(3).assets.air
  expect(air.series.map(([, v]) => v)).toEqual([40, 10])
  expect(renderToStaticMarkup(<TelemetryChart latest={air.agl} series={air.series} />)).toContain(
    'latest 30.0 metres',
  )
})
