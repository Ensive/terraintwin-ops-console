import Ajv2020 from 'ajv/dist/2020'
import schema from '../../../../services/api/contracts/event.json'
import type { Recorded } from './model'
const ajv = new Ajv2020({
  strict: false,
  formats: {
    'date-time': (s: string) => /^\d{4}-\d\d-\d\dT/.test(s) && Number.isFinite(Date.parse(s)),
  },
})
const check = ajv.compile(schema)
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
