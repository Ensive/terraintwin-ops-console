import { Component, type ReactNode } from 'react'
export function Panel({
  title,
  kicker,
  action,
  children,
  className = '',
}: {
  title: string
  kicker?: ReactNode
  action?: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <section className={'panel ' + className}>
      <header className="panel-title">
        <div>
          {kicker && <small>{kicker}</small>}
          <h2>{title}</h2>
        </div>
        {action}
      </header>
      {children}
    </section>
  )
}
export class RendererBoundary extends Component<{ children: ReactNode; label: string }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  render() {
    return this.state.failed ? (
      <div className="empty">
        <strong>{this.props.label} unavailable</strong>
        <p>Use the site map and waypoint list to continue inspection.</p>
        <button onClick={() => this.setState({ failed: false })}>Retry renderer</button>
      </div>
    ) : (
      this.props.children
    )
  }
}
