import { useState } from 'react'
import { useQuery, useQueryClient, useMutation } from '@tanstack/react-query'
import { api } from './api'
import { channelFailure } from './contact'
import type { Frame } from '../data/model'
import { errorText, type Run } from './models'
import './decisions.css'

interface RecordEntry {
  finding_id: string
  version: number
  sim_time_ms: number
  expires_at: string
  recorded_at: string
  state: string
  detail: {
    trigger: string
    captured_at: string
    capture_age_ms: number | null
    uncertainty_m: number | null
    actor?: string
    rationale?: string
    reason?: string
    options: Record<string, string>
    repeat_finding_id?: string
    request?: { expires_at: string }
  }
}
interface Props {
  frame: Frame
  run: Run
  writable: boolean
  actor?: string
  sessionEpoch: number
  onFinding: (id: string) => void
}
const labels: Record<string, string> = {
  repeat: 'Repeat capture',
  defer: 'Defer for handover',
  close: 'Close incomplete',
}

export function Decisions(props: Props) {
  const { run, frame } = props
  const replay = frame.mode === 'replay'
  const revision = replay ? frame.replayRevision : undefined
  const history = useQuery({
    queryKey: ['decisions', run.id, revision],
    queryFn: () =>
      api<RecordEntry[]>('/runs/' + run.id + '/decisions' + (replay ? '?revision=' + revision : '')),
    refetchInterval: replay ? false : 1500,
    enabled: !replay || revision !== undefined,
  })
  const groups = new Map<string, RecordEntry[]>()
  for (const entry of history.data ?? []) {
    if (replay && entry.sim_time_ms > frame.timeMs) continue
    const entries = groups.get(entry.finding_id) ?? []
    entries.push(entry)
    groups.set(entry.finding_id, entries)
  }
  if (history.error) return <p role="alert">Decision history unavailable · {errorText(history.error)}</p>
  if (!groups.size) return null
  return (
    <section className="decision-queue" aria-label="Inspection decisions">
      <h2>Inspection decisions</h2>
      {[...groups].map(([id, entries]) => (
        <Decision key={id} {...props} entries={entries} />
      ))}
    </section>
  )
}

function Decision({
  run,
  frame,
  writable,
  actor,
  sessionEpoch,
  onFinding,
  entries,
}: Props & { entries: RecordEntry[] }) {
  const item = entries[entries.length - 1]
  const { detail, state, finding_id: fid } = item
  const [rationale, setRationale] = useState('')
  const [offline, setOffline] = useState(false)
  const qc = useQueryClient()
  const send = useMutation({
    networkMode: 'always',
    retry: false,
    mutationFn: (body: object) => api('/runs/' + run.id + '/decisions/' + fid, 'POST', body),
    onSettled: () => {
      for (const key of ['decisions', 'commands', 'findings'])
        qc.invalidateQueries({ queryKey: [key, run.id] })
    },
  })
  const replay = frame.mode === 'replay'
  const blocked =
    channelFailure(run) ||
    (!['running', 'holding'].includes(run.state) ? 'Requires a running or held mission' : '')
  const expired = !replay && new Date(item.expires_at).getTime() <= Date.now()
  const canAct = !replay && writable && actor && state === 'open' && !expired
  const uncertain = send.isError && state === 'open'
  const submit = (choice: string) => {
    setOffline(!navigator.onLine)
    if (!canAct || !navigator.onLine || send.isPending || uncertain) return
    send.mutate({
      choice,
      actor,
      rationale: rationale.trim(),
      version: item.version,
      expected_version: run.control_version,
      session_epoch: sessionEpoch,
      idempotency_key: crypto.randomUUID(),
      expires_at: new Date(Date.now() + 8000).toISOString(),
    })
  }
  return (
    <details className="checkpoint" open={state === 'open'}>
      <summary>
        {detail.trigger} ·{' '}
        <strong>{expired && state === 'open' ? 'expired' : state.replaceAll('_', ' ')}</strong>
      </summary>
      <p>
        Unverified coverage · Captured {detail.captured_at} · Fix age{' '}
        {detail.capture_age_ms === null ? 'unknown' : detail.capture_age_ms + ' ms'} · Uncertainty{' '}
        {detail.uncertainty_m === null ? 'unknown' : detail.uncertainty_m + ' m'}
      </p>
      <button onClick={() => onFinding(fid)}>Inspect evidence</button>
      {detail.repeat_finding_id && (
        <button onClick={() => onFinding(detail.repeat_finding_id!)}>Inspect repeat</button>
      )}
      {detail.actor && (
        <p>
          {detail.actor} · {detail.rationale}
        </p>
      )}
      <ol>
        {entries.map((e) => (
          <li key={e.version}>
            {e.sim_time_ms} ms · {e.state.replaceAll('_', ' ')} · {e.detail.reason ?? e.recorded_at}
          </li>
        ))}
      </ol>
      {state === 'accepted' && !replay && (
        <p role="status">
          {' '}
          {detail.request && Date.parse(detail.request.expires_at) <= Date.now()
            ? 'Deadline passed.'
            : 'Awaiting a durable simulator receipt.'}{' '}
          Execution remains unconfirmed.
        </p>
      )}
      {canAct && (
        <label>
          Decision rationale{' '}
          <input
            maxLength={500}
            disabled={uncertain || send.isPending}
            value={rationale}
            onChange={(e) => setRationale(e.target.value)}
          />
        </label>
      )}
      {Object.entries(detail.options).map(([choice, explanation]) => (
        <p key={choice}>
          {canAct ? (
            <button
              disabled={
                uncertain || send.isPending || !rationale.trim() || (choice === 'repeat' && !!blocked)
              }
              onClick={() => submit(choice)}
            >
              {labels[choice]}
            </button>
          ) : (
            <strong>{labels[choice]}</strong>
          )}{' '}
          {explanation} {choice === 'repeat' && canAct && blocked}
        </p>
      ))}
      {state === 'open' && <p>Decision deadline {item.expires_at}</p>}
      {offline && <p role="alert">Offline. Reconnect and choose again.</p>}
      {uncertain && !replay && (
        <>
          <p role="alert">{errorText(send.error)} · Check the latest decision before retrying.</p>
          {canAct && (
            <button
              onClick={() => {
                setOffline(!navigator.onLine)
                if (navigator.onLine && send.variables) send.mutate(send.variables)
              }}
            >
              Retry original decision
            </button>
          )}
          <button onClick={() => send.reset()}>Dismiss uncertainty</button>
        </>
      )}
    </details>
  )
}
