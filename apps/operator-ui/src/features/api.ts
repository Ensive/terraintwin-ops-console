export async function api<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  headers: HeadersInit = {},
): Promise<T> {
  const form = body instanceof FormData
  const response = await fetch('/api' + path, {
    method,
    credentials: 'same-origin',
    headers: form ? headers : { 'Content-Type': 'application/json', ...headers },
    body: body === undefined ? undefined : form ? body : JSON.stringify(body),
    signal: AbortSignal.timeout(15000),
  })
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    const detail = data.detail ?? data.error?.message ?? data.message
    throw new Error(
      typeof detail === 'string'
        ? detail
        : response.status === 403
          ? 'Viewer access · operator permission required'
          : response.status === 429
            ? 'The demo is at capacity. Try again shortly.'
            : 'Request failed (' + response.status + ')',
    )
  }
  return response.json()
}
export async function localData<T>(path: string): Promise<T> {
  const response = await fetch('/site/' + path)
  if (!response.ok) throw new Error('Site fixture unavailable')
  return response.json()
}
export interface Session {
  role: string
  workspace: string
  actor: string
  deployment?: 'local' | 'public' | 'team'
}
export class TeamSignInRequired extends Error {}
export async function establishSession(): Promise<Session> {
  const response = await fetch('/api/session', { credentials: 'same-origin' })
  if (response.status === 401 && response.headers.get('X-Terrain-Mode') === 'team')
    throw new TeamSignInRequired()
  if (response.status === 401) return api<Session>('/session', 'POST', { role: 'operator' })
  if (!response.ok) throw new Error('Session unavailable (' + response.status + ')')
  return response.json()
}
