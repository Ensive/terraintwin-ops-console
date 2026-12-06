import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CornerDownLeft, Pause, Play, Square, Plus } from 'lucide-react'
import { api } from './api'
import { errorText, type CommandAction, type Command, type Run } from './models'
import { CommandFeedback } from '../components/Status'
export function CommandBar({
  run,
  mission,
  writable,
  onNew,
  sessionEpoch,
}: {
  run?: Run
  mission: string
  writable: boolean
  onNew: (run: Run) => void
  sessionEpoch: number
}) {
  const [submitted, setSubmitted] = useState<Command | null>(null),
    [confirm, setConfirm] = useState(false)
  const [intentKey, setIntentKey] = useState<string | null>(null)
  const qc = useQueryClient()
  const commands = useQuery({
    queryKey: ['commands', run?.id],
    queryFn: () => api<Command[]>('/runs/' + run!.id + '/commands'),
    enabled: !!run,
    refetchInterval: submitted?.status === 'accepted' ? 500 : 2500,
  })
  const execute = useMutation({
    mutationFn: (action: CommandAction) => {
      const key = crypto.randomUUID()
      setIntentKey(key)
      setSubmitted(null)
      return api<Command>('/runs/' + run!.id + '/commands', 'POST', {
        action,
        idempotency_key: key,
        session_epoch: sessionEpoch,
        expected_version: run!.control_version,
        expires_at: new Date(Date.now() + 8000).toISOString(),
        mode: 'live',
      })
    },
    onSuccess: (c) => {
      setSubmitted(c)
      qc.invalidateQueries({ queryKey: ['commands', run?.id] })
      qc.invalidateQueries({ queryKey: ['runs', mission] })
    },
  })
  const create = useMutation({
    mutationFn: () => api<Run>('/missions/' + mission + '/runs', 'POST', {}),
    onSuccess: (r) => {
      setSubmitted(null)
      onNew(r)
    },
  })
  const command = commands.data?.find((c) => c.idempotency_key === intentKey) ?? submitted
  const working = execute.isPending || command?.status === 'accepted' || !writable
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
              <button className="primary" disabled={working} onClick={() => execute.mutate('start')}>
                <Play size={15} />
                Start simulation
              </button>
            )}
            {run.state === 'running' && (
              <button className="primary" disabled={working} onClick={() => execute.mutate('hold')}>
                <Pause size={15} />
                Hold simulation
              </button>
            )}
            {run.state === 'holding' && (
              <button className="primary" disabled={working} onClick={() => execute.mutate('resume')}>
                <Play size={15} />
                Resume
              </button>
            )}
            {['running', 'holding'].includes(run.state) && (
              <button disabled={working} onClick={() => execute.mutate('return_home')}>
                <CornerDownLeft size={15} />
                Return home
              </button>
            )}
            {run.state !== 'ready' && (
              <button
                disabled={working}
                className={confirm ? 'danger' : ''}
                onClick={() => {
                  if (confirm) {
                    execute.mutate('abort')
                    setConfirm(false)
                  } else setConfirm(true)
                }}
              >
                <Square size={13} />
                {confirm ? 'Confirm abort' : 'Abort'}
              </button>
            )}
            {confirm && <button onClick={() => setConfirm(false)}>Cancel</button>}
          </>
        )}
      </div>
      {execute.isPending ? (
        <CommandFeedback status="requested" />
      ) : execute.error && !command ? (
        <CommandFeedback status="unknown" reason={errorText(execute.error)} />
      ) : (
        command && <CommandFeedback status={command.status} reason={command.reason} />
      )}
      {create.error && <CommandFeedback status="rejected" reason={errorText(create.error)} />}
    </div>
  )
}
