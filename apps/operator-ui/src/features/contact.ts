import type { Run } from './models'

export const reportWindowMs = 5000
export function deviceLink(report: Run['last_report_at'], now = Date.now()) {
  if (!report || !Number.isFinite(Date.parse(report))) return 'Unknown'
  const age = now - Date.parse(report)
  return age >= 0 && age < reportWindowMs ? 'Available' : 'Stale'
}
export function channelFailure(run: Run) {
  if (run.scenario_flags.link_down) return 'Simulator link interrupted'
  const link = deviceLink(run.last_report_at)
  return link === 'Available' ? '' : link === 'Unknown' ? 'Awaiting device report' : 'Device report stale'
}
