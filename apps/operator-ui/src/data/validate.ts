import check from 'virtual:event-check'
import type { Recorded } from './model'

export function canonical(value: unknown, run: string): value is Recorded {
  if (!check(value)) return false
  const e = value as unknown as Recorded
  return (
    e.run_id === run &&
    Number.isSafeInteger(e.cursor) &&
    e.cursor > 0 &&
    (e.type !== 'pose' || Number(e.payload.measurement_time_ms) <= e.sim_time_ms) &&
    (e.type !== 'gap' || Number(e.payload.end_ms) >= Number(e.payload.start_ms))
  )
}
