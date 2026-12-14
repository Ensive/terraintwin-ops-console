import { afterEach, expect, test, vi } from 'vitest'
import { establishSession } from './api'

const visitor = { role: 'operator', workspace: 'guest-example', deployment: 'public' }
afterEach(() => vi.unstubAllGlobals())

test('opening a public session preserves the workspace assigned to the existing cookie', async () => {
  const fetch = vi.fn().mockResolvedValue(Response.json(visitor))
  vi.stubGlobal('fetch', fetch)
  expect(await establishSession()).toEqual(visitor)
  expect(fetch.mock.calls).toEqual([['/api/session', { credentials: 'same-origin' }]])
})

test('an anonymous visitor requests one same-origin operator session', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(new Response(null, { status: 401 }))
    .mockResolvedValueOnce(Response.json(visitor))
  vi.stubGlobal('fetch', fetch)
  expect(await establishSession()).toEqual(visitor)
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(fetch).toHaveBeenLastCalledWith(
    '/api/session',
    expect.objectContaining({
      method: 'POST',
      credentials: 'same-origin',
      body: JSON.stringify({ role: 'operator' }),
    }),
  )
})

test('a session capacity limit is visible and does not trigger a retry with another role', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValueOnce(new Response(null, { status: 401 }))
    .mockResolvedValueOnce(new Response(null, { status: 429 }))
  vi.stubGlobal('fetch', fetch)
  await expect(establishSession()).rejects.toThrow('The demo is at capacity')
  expect(fetch).toHaveBeenCalledTimes(2)
})

test('team mode never provisions a demo operator for an expired cookie', async () => {
  const fetch = vi
    .fn()
    .mockResolvedValue(new Response(null, { status: 401, headers: { 'X-Terrain-Mode': 'team' } }))
  vi.stubGlobal('fetch', fetch)
  const { TeamSignInRequired } = await import('./api')
  await expect(establishSession()).rejects.toBeInstanceOf(TeamSignInRequired)
  expect(fetch).toHaveBeenCalledTimes(1)
})
