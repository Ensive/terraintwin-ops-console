import { useEffect, useState } from 'react'
import { api, type Session } from './api'
import { errorText } from './models'

export function TeamSignIn() {
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  return (
    <main className="content">
      <form
        className="panel"
        onSubmit={async (event) => {
          event.preventDefault()
          const data = new FormData(event.currentTarget)
          setBusy(true)
          try {
            await api(
              '/team/session',
              'POST',
              { workspace: data.get('workspace') },
              {
                Authorization: 'Bearer ' + data.get('credential'),
              },
            )
            location.reload()
          } catch (error) {
            setMessage(errorText(error))
            setBusy(false)
          }
        }}
      >
        <h1>TerrainTwin team sign-in</h1>
        <p>Use your assigned workspace and private access credential.</p>
        <p>
          <label>
            Workspace <input name="workspace" placeholder="team-north" autoComplete="username" required />
          </label>
        </p>
        <p>
          <label>
            Access credential{' '}
            <input type="password" autoComplete="current-password" name="credential" required />
          </label>
        </p>
        <button className="primary" disabled={busy}>
          Sign in
        </button>
        {message && <p role="alert">{message}</p>}
      </form>
    </main>
  )
}

export function TeamProfile({ session }: { session: Session }) {
  const [error, setError] = useState('')
  useEffect(() => {
    // Drop the page (including the worker and Query cache) if another tab changes
    // identity, membership ends or we cannot confirm the lease. No offline team mode.
    let active = true
    let checking = false
    async function check() {
      if (checking) return
      checking = true
      try {
        const response = await fetch('/api/session', { signal: AbortSignal.timeout(5000), cache: 'no-store' })
        const current: Session = await response.json()
        if (
          response.ok &&
          session.actor === current.actor &&
          session.workspace === current.workspace &&
          session.role === current.role
        )
          return
      } catch {
        // Connection failure also locks the workspace.
      } finally {
        checking = false
      }
      if (active) location.reload()
    }
    const timer = setInterval(check, 5000)
    window.addEventListener('pageshow', check)
    document.addEventListener('visibilitychange', check)
    return () => {
      active = false
      clearInterval(timer)
      window.removeEventListener('pageshow', check)
      document.removeEventListener('visibilitychange', check)
    }
  }, [session])
  return (
    <>
      <button
        className="profile"
        title={session.actor}
        onClick={async () => {
          try {
            await api('/team/session', 'DELETE')
            location.reload()
          } catch (e) {
            setError(errorText(e))
          }
        }}
      >
        <span>
          <b>Sign out · {session.role}</b>
          <small>{session.workspace}</small>
        </span>
      </button>
      {error && <p role="alert">{error}</p>}
    </>
  )
}
