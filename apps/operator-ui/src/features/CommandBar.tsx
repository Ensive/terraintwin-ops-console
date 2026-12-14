import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CornerDownLeft, Pause, Play, Square, Plus } from 'lucide-react'
import { api } from './api'
import { errorText, type CommandAction, type Command, type Run } from './models'
import { channelFailure } from './contact'
import { CommandFeedback } from '../components/Status'
interface Intent {
  action: CommandAction
  actor: string
  session_epoch: number
  expected_version: number
  idempotency_key: string
  expires_at: string
  mode: 'live'
}
function useCommands(run?: Run) {
  return useQuery({
    queryKey: ['commands', run?.id],
    queryFn: () => api<Command[]>('/runs/' + run!.id + '/commands'),
    enabled: !!run,
    refetchInterval: (q) => (q.state.data?.some((c) => c.status === 'accepted') ? 500 : 2500),
  })
}

export function ControlRecord({ run }: { run: Run }) {
  const commands = useCommands(run)
  const confirmed = commands.data?.find((c) => ['applied', 'expired', 'rejected'].includes(c.status))
  const description = (c: Command) =>
    [
      c.action.replaceAll('_', ' '),
      c.status,
      c.reason,
      c.actor,
      'requested ' + new Date(c.created_at).toISOString(),
    ].join(' · ')
  return (
    <details className="control-record">
      <summary>
        Command history · {confirmed ? 'Last outcome · ' + description(confirmed) : 'No confirmed outcome'}
      </summary>
      {commands.error && <p role="alert">{errorText(commands.error)}</p>}
      {commands.data?.map((c) => (
        <p key={c.id}>{description(c)}</p>
      ))}
    </details>
  )
}
export function CommandBar({
  run,
  mission,
  actor,
  revision,
  writable,
  onNew,
  sessionEpoch,
}: {
  run?: Run
  mission: string
  actor?: string
  revision: number
  writable: boolean
  onNew: (run: Run) => void
  sessionEpoch: number
}) {
  const [submitted, setSubmitted] = useState<Command | null>(null),
    [confirm, setConfirm] = useState(false)
  const [offline, setOffline] = useState(false)
  const qc = useQueryClient()
  const commands = useCommands(run)
  const execute = useMutation({
    networkMode: 'always',
    retry: false,
    mutationFn: (intent: Intent) => api<Command>('/runs/' + run!.id + '/commands', 'POST', intent),
    onSuccess: (c) => {
      setSubmitted(c)
      qc.invalidateQueries({ queryKey: ['commands', run?.id] })
      qc.invalidateQueries({ queryKey: ['runs', mission] })
    },
  })
  const create = useMutation({
    networkMode: 'always',
    mutationFn: () => api<Run>('/missions/' + mission + '/runs', 'POST', { expected_revision: revision }),
    onSuccess: (r) => {
      setSubmitted(null)
      onNew(r)
    },
  })
  const send = (intent: Intent) => {
    setOffline(!navigator.onLine)
    if (!navigator.onLine) return
    setSubmitted(null)
    execute.mutate(intent)
  }
  const act = (action: CommandAction) => {
    if (!run || !actor || !writable || channelFailure(run)) return
    send({
      action,
      actor,
      idempotency_key: crypto.randomUUID(),
      session_epoch: sessionEpoch,
      expected_version: run.control_version,
      expires_at: new Date(Date.now() + 8000).toISOString(),
      mode: 'live',
    })
  }
  const command =
    commands.data?.find(
      (c) => c.idempotency_key === execute.variables?.idempotency_key && c.actor === actor,
    ) ?? submitted
  const pending =
    commands.data?.find((c) => c.status === 'accepted') ??
    (command?.status === 'accepted' ? command : undefined)
  const uncertain = execute.isError && !command
  const unavailable = run && channelFailure(run)
  // Command history and the run snapshot refresh independently. Do not offer
  // a new action against a version superseded by a known durable receipt.
  const refreshing =
    run &&
    [command, ...(commands.data ?? [])].some(
      (c) => c?.status === 'applied' && (c.delivery_version ?? 0) > run.control_version,
    )
  const working =
    refreshing || execute.isPending || Boolean(pending || unavailable) || uncertain || !writable || !actor
  const ended = !run || ['aborted', 'completed'].includes(run.state)
  return (
    <div className="command-wrap">
      <div className="actions">
        {ended ? (
          <button
            className="primary"
            disabled={!writable || create.isPending}
            onClick={() => create.mutate()}
          >
            <Plus size={15} />
            New run
          </button>
        ) : (
          <>
            {run.state === 'ready' && (
              <button className="primary" disabled={working} onClick={() => act('start')}>
                <Play size={15} />
                Start simulation
              </button>
            )}
            {(run.state === 'running' || run.state === 'returning') && (
              <button className="primary" disabled={working} onClick={() => act('hold')}>
                <Pause size={15} />
                Hold simulation
              </button>
            )}
            {run.state === 'holding' && (
              <button className="primary" disabled={working} onClick={() => act('resume')}>
                <Play size={15} />
                Resume
              </button>
            )}
            {['running', 'holding'].includes(run.state) && (
              <button disabled={working} onClick={() => act('return_home')}>
                <CornerDownLeft size={15} />
                Return home
              </button>
            )}
            <button
              disabled={working}
              className={confirm ? 'danger' : ''}
              onClick={() => {
                if (confirm) {
                  act('abort')
                  setConfirm(false)
                } else setConfirm(true)
              }}
            >
              <Square size={13} />
              {confirm ? 'Confirm abort' : 'Abort'}
            </button>
            {confirm && <button onClick={() => setConfirm(false)}>Cancel</button>}
          </>
        )}
      </div>
      {offline && (
        <div role="alert" className="feedback warning">
          Offline · Nothing sent. Reconnect and choose the action again.
        </div>
      )}
      {refreshing && <p role="status">Updating controls after simulator confirmation…</p>}
      {!ended && unavailable && (
        <div className="feedback warning">Command channel unavailable · {unavailable}</div>
      )}
      {execute.isPending ? (
        <CommandFeedback status="requested" />
      ) : uncertain && execute.variables ? (
        <>
          <CommandFeedback status="unknown" reason={errorText(execute.error)} />
          <button disabled={!writable || Boolean(unavailable)} onClick={() => send(execute.variables!)}>
            Retry original request
          </button>
          <button onClick={() => execute.reset()}>Dismiss uncertainty</button>
        </>
      ) : pending ? (
        <CommandFeedback
          status={pending.status}
          reason={
            Date.parse(pending.expires_at) <= Date.now()
              ? 'Deadline passed · execution remains unconfirmed'
              : pending.reason
          }
        />
      ) : (
        command && <CommandFeedback status={command.status} reason={command.reason} />
      )}
      {create.error && <CommandFeedback status="rejected" reason={errorText(create.error)} />}
    </div>
  )
}
