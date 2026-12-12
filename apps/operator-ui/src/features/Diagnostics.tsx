import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Activity, RadioTower } from 'lucide-react'
import { deviceLink } from './contact'
import { api } from './api'
import type { Run } from './models'
import { errorText } from './models'
import { Panel } from '../components/Panel'
import { Notice, Status } from '../components/Status'
import { pauseStream, reconnectStream, type useTelemetry } from '../data/telemetry'
type Frame = ReturnType<typeof useTelemetry>
interface Diagnostics {
  committed: number
  duplicates: number
  permanent_loss: number
  edge_buffered: number | null
  edge_reported_at: string | null
  link_down: boolean
  command_counts: Record<string, number>
  http_sample_count?: number
  http_p95_ms?: number | null
  audit: { id: number; at: string; action: string; result: string; actor: string; correlation_id: string }[]
  traces?: {
    name: string
    trace_id: string
    span_id: string
    duration_ms: number
    attributes: Record<string, string | number>
  }[]
}
export function DiagnosticsView({ run, frame, writable }: { run: Run; frame: Frame; writable: boolean }) {
  const qc = useQueryClient()
  const d = useQuery({
    queryKey: ['diagnostics', run.id],
    queryFn: () => api<Diagnostics>('/runs/' + run.id + '/diagnostics'),
    refetchInterval: 1500,
  })
  const r = useQuery({
    queryKey: ['readiness'],
    queryFn: () => api('/ready'),
    refetchInterval: 5000,
  })
  const change = useMutation({
    mutationFn: (body: Partial<Run['scenario_flags']>) => api('/runs/' + run.id + '/scenario', 'POST', body),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['runs', run.mission_id] })
      qc.invalidateQueries({ queryKey: ['diagnostics', run.id] })
    },
  })
  const value = (n: unknown) => (typeof n === 'number' ? n.toLocaleString() : 'Unknown')
  return (
    <div className="diag-grid">
      <Panel
        title="Browser stream"
        kicker={
          <>
            <Activity size={12} /> Client diagnostics
          </>
        }
        action={<Status tone={frame.stream === 'connected' ? 'good' : 'warn'}>{frame.stream}</Status>}
      >
        <dl className="data-list inset">
          {Object.entries({
            'Ingestion cursor': frame.metrics.cursor,
            'Worker events received': frame.metrics.received,
            'Invalid messages': frame.metrics.invalid,
            'Coalesced display updates': frame.metrics.coalesced,
            Reconnects: frame.metrics.reconnects,
            'Recorded gaps': frame.metrics.gaps,
            'Source sequence jumps': frame.metrics.sourceJumps,
            'Reordered source records': frame.metrics.reordered,
            'Records in last display batch': frame.metrics.queuedForDisplay,
            'Frame assembly (ms)': Number(frame.metrics.workerMs.toFixed(2)),
            'Replay events loaded': frame.metrics.cacheEvents,
          }).map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{value(v)}</dd>
            </div>
          ))}
        </dl>
      </Panel>
      <Panel
        title="Persistence & edge"
        kicker={
          <>
            <RadioTower size={12} /> Server diagnostics
          </>
        }
        action={<Status tone={r.isSuccess ? 'good' : 'warn'}>{r.isSuccess ? 'Ready' : 'Unavailable'}</Status>}
      >
        <dl className="data-list inset">
          {Object.entries({
            'Committed events': value(d.data?.committed),
            'Duplicates reconciled': value(d.data?.duplicates),
            'Permanent loss': value(d.data?.permanent_loss),
            ...(d.data && 'http_p95_ms' in d.data
              ? {
                  'API duration p95 (ms)': value(d.data.http_p95_ms),
                  'HTTP timing samples': value(d.data.http_sample_count),
                }
              : {}),
            'Queue · last known': value(d.data?.edge_buffered),
            'Queue report captured': d.data?.edge_reported_at
              ? new Date(d.data.edge_reported_at).toLocaleTimeString()
              : 'Unknown',
            'Device link': deviceLink(run.last_report_at),
            'Last device contact': run.last_report_at
              ? new Date(run.last_report_at).toLocaleTimeString()
              : 'Unknown',
            'Outage switch · simulator only': d.data ? (d.data.link_down ? 'On' : 'Off') : 'Unknown',
            ...Object.fromEntries(
              Object.values(frame.assets).map((a) => [
                a.id.toUpperCase(),
                a.quality.replace('_', ' ') +
                  ' · fix age ' +
                  (a.ageMs / 1000).toFixed(1) +
                  ' s · ±' +
                  a.uncertainty.toFixed(1) +
                  ' m',
              ]),
            ),
          }).map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
        {d.error && <Notice>{errorText(d.error)}</Notice>}
      </Panel>
      <Panel title="Scenario controls" kicker="Simulator-only debug controls">
        <div className="panel-body">
          <p>
            Reports younger than 5 seconds show an available device link. The queue stays at its last reported
            value during outages. Browser heartbeats do not update a position fix.
          </p>
          <div className="diag-actions">
            <button
              disabled={!writable || change.isPending}
              onClick={() =>
                change.mutate({
                  gnss_degraded: !run.scenario_flags.gnss_degraded,
                })
              }
            >
              {run.scenario_flags.gnss_degraded ? 'Restore GNSS' : 'Degrade GNSS'}
            </button>
            <button
              disabled={!writable || change.isPending}
              onClick={() => change.mutate({ link_down: !run.scenario_flags.link_down })}
            >
              {run.scenario_flags.link_down ? 'Restore asset link' : 'Interrupt asset link'}
            </button>
          </div>
          {change.error && <Notice>{errorText(change.error)}</Notice>}
        </div>
      </Panel>
      <Panel title="Browser connection drill" kicker="Local display only">
        <div className="panel-body">
          <p>Pause this browser’s stream while the simulator continues sending data to the API.</p>
          <div className="diag-actions">
            <button onClick={() => pauseStream()}>Disconnect browser</button>
            <button onClick={() => reconnectStream()}>Reconnect</button>
          </div>
        </div>
      </Panel>
      <Panel title="Recent trace spans" kicker="OpenTelemetry · current API process">
        <div className="inspect-list">
          {d.data?.traces?.length ? (
            d.data.traces.slice(0, 12).map((s) => (
              <details key={s.span_id}>
                <summary>
                  <b>{s.name}</b> {s.duration_ms.toFixed(2)} ms
                </summary>
                <dl className="data-list">
                  <dt>Trace ID</dt>
                  <dd>{s.trace_id}</dd>
                  <dt>Correlation ID</dt>
                  <dd>{s.attributes['correlation.id'] ?? 'Unknown'}</dd>
                </dl>
              </details>
            ))
          ) : (
            <p>No current spans for this run.</p>
          )}
        </div>
      </Panel>
      <Panel title="Run audit" kicker="Persisted operator actions">
        <div className="inspect-list">
          {d.data?.audit?.length ? (
            d.data.audit.slice(0, 12).map((e) => (
              <details key={e.id}>
                <summary>
                  <b>{e.action}</b> {e.actor} · {new Date(e.at).toLocaleTimeString()}
                </summary>
                <dl className="data-list">
                  <dt>Result</dt>
                  <dd>{e.result}</dd>
                  <dt>Correlation ID</dt>
                  <dd>{e.correlation_id}</dd>
                </dl>
              </details>
            ))
          ) : (
            <p>No audit entries available.</p>
          )}
        </div>
      </Panel>
    </div>
  )
}
