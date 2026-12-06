import { AlertTriangle, Circle, History, ScanLine, Timer, WifiOff } from 'lucide-react'
import type { ReactNode } from 'react'

export function Status({
  children,
  tone = 'muted',
}: {
  children: ReactNode
  tone?: 'good' | 'warn' | 'bad' | 'muted' | 'blue'
}) {
  return (
    <span className={'status ' + tone}>
      <i aria-hidden />
      {children}
    </span>
  )
}
export function Quality({ source, ageMs }: { source?: string; ageMs?: number }) {
  if (!source || ageMs === undefined) return <Status>Awaiting pose</Status>
  if (ageMs > 3000) return <Status tone="warn">Stale · {(ageMs / 1000).toFixed(0)}s</Status>
  if (source !== 'gnss') return <Status tone="warn">{source.replace('_', ' ')}</Status>
  return <Status tone="good">GNSS fix</Status>
}
export function CommandFeedback({ status, reason }: { status: string; reason?: string }) {
  return (
    <div
      role="status"
      className={'feedback ' + (['rejected', 'expired', 'unknown'].includes(status) ? 'warning' : '')}
    >
      {status === 'applied' ? <Circle size={14} /> : <Timer size={14} />}
      <span>
        <b>Command {status}</b>
        {reason && ' · ' + reason}
      </span>
    </div>
  )
}
export function StreamStatus({ status }: { status: string }) {
  return (
    <span className={'stream-status ' + (status === 'connected' || status === 'live' ? 'good' : 'warn')}>
      {status === 'connected' || status === 'live' ? <span className="live-dot" /> : <WifiOff size={13} />}{' '}
      Stream {status}
    </span>
  )
}
export function EmptyFindings() {
  return (
    <div className="empty compact">
      <ScanLine />
      <div>
        <strong>No observations yet</strong>
        <p>Inspection findings appear here when the simulator records them.</p>
      </div>
    </div>
  )
}
export function HistoricalBanner({ onLive }: { onLive: () => void }) {
  return (
    <div className="historical">
      <History size={17} />
      <span>
        <b>Historical replay</b> · Recorded event time
      </span>
      <button onClick={onLive}>Return to live</button>
    </div>
  )
}
export function Notice({ children }: { children: ReactNode }) {
  return (
    <div role="alert" className="feedback warning">
      <AlertTriangle size={15} />
      <span>{children}</span>
    </div>
  )
}
