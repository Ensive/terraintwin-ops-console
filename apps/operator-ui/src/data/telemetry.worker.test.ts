import { afterEach, expect, test, vi } from 'vitest'

// Drive the worker's real message protocol and recording validator. Only the
// transport and clock are controlled, including one successful page before 429.
async function openRecording(pageResponse: (attempt: number) => Response) {
  vi.useFakeTimers()
  vi.resetModules()
  vi.stubGlobal('self', {})
  const post = vi.fn()
  vi.stubGlobal('postMessage', post)
  const cursors: number[] = []
  let attempts = 0
  vi.stubGlobal('fetch', async (path: string) => {
    if (path === '/initial') return Response.json([])
    if (path.endsWith('/snapshot')) return Response.json({ revision: 2 })
    const cursor = Number(new URL(path, 'https://example.test').searchParams.get('after'))
    cursors.push(cursor)
    if (cursor === 0) return recordedPage(1)
    return pageResponse(++attempts)
  })
  await import('./telemetry.worker')
  function send(data: object) {
    self.onmessage!.call(self, new MessageEvent('message', { data }))
  }
  send({ kind: 'init', id: 'r', recording: { url: '/initial', revision: 0, startMs: 0 } })
  await vi.advanceTimersByTimeAsync(0)
  send({ kind: 'load', token: 1 })
  await vi.advanceTimersByTimeAsync(0)
  return { cursors, post, send }
}

function recordedPage(cursor: number) {
  const timestamp = '2026-01-01T10:00:00Z'
  return Response.json({
    revision: 2, cursor, events: [{
      schema_version: 1, mission_id: 'm', run_id: 'r', asset_id: null, event_id: String(cursor),
      source_id: 'edge', source_epoch: 'one', source_sequence: cursor, sim_time_ms: cursor,
      cursor, captured_at: timestamp, received_at: timestamp, backfilled: false,
      type: 'diagnostic', payload: { message: 'Test reading' },
    }],
  })
}

function throttled(after = '1') {
  return new Response(null, { status: 429, headers: { 'Retry-After': after } })
}

afterEach(() => {
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

test('a throttled replay waits then continues at the last confirmed cursor', async () => {
  const { cursors, post } = await openRecording(attempt => attempt === 1 ? throttled('2') : recordedPage(2))
  await vi.advanceTimersByTimeAsync(1999)
  expect(cursors).toEqual([0, 1])
  await vi.advanceTimersByTimeAsync(1)
  expect(cursors).toEqual([0, 1, 1])
  expect(post).toHaveBeenCalledWith({ kind: 'done', token: 1 })
})

test('a superseding replay cancels the previous delayed read', async () => {
  const { cursors, post, send } = await openRecording(attempt => attempt === 1 ? throttled() : recordedPage(2))
  send({ kind: 'load', token: 2 })
  await vi.advanceTimersByTimeAsync(2000)
  expect(cursors).toEqual([0, 1, 0, 1])
  expect(post).toHaveBeenCalledWith({ kind: 'done', token: 1, error: expect.stringMatching(/abort|supersed/i) })
  expect(post).toHaveBeenCalledWith({ kind: 'done', token: 2 })
})

test('persistent throttling ends after three retries and surfaces the error', async () => {
  const { cursors, post } = await openRecording(() => throttled())
  await vi.advanceTimersByTimeAsync(15000)
  expect(cursors).toEqual([0, 1, 1, 1, 1])
  expect(post).toHaveBeenCalledWith({ kind: 'done', token: 1, error: expect.stringContaining('429') })
})

test('an authorization failure is surfaced immediately', async () => {
  const { cursors, post } = await openRecording(() => new Response(null, { status: 403 }))
  await vi.advanceTimersByTimeAsync(10000)
  expect(cursors).toEqual([0, 1])
  expect(post).toHaveBeenCalledWith({ kind: 'done', token: 1, error: expect.stringContaining('403') })
})

test('a Retry-After HTTP date delays the read until that instant', async () => {
  const { cursors, post } = await openRecording(attempt =>
    attempt === 1 ? throttled(new Date(Date.now() + 3000).toUTCString()) : recordedPage(2))
  const delay = 3000 - Date.now() % 1000
  await vi.advanceTimersByTimeAsync(delay - 1)
  expect(cursors).toEqual([0, 1])
  await vi.advanceTimersByTimeAsync(1)
  expect(post).toHaveBeenCalledWith({ kind: 'done', token: 1 })
})

test('a missing retry header uses a local backoff', async () => {
  const { cursors, post } = await openRecording(attempt =>
    attempt === 1 ? new Response(null, { status: 429 }) : recordedPage(2))
  await vi.advanceTimersByTimeAsync(999)
  expect(cursors).toEqual([0, 1])
  await vi.advanceTimersByTimeAsync(1)
  expect(post).toHaveBeenCalledWith({ kind: 'done', token: 1 })
})

test('a server cooldown beyond the waiting limit surfaces the error without an early retry', async () => {
  const { cursors, post } = await openRecording(() => throttled('60'))
  await vi.advanceTimersByTimeAsync(61000)
  expect(cursors).toEqual([0, 1])
  expect(post).toHaveBeenCalledWith({ kind: 'done', token: 1, error: expect.stringContaining('429') })
})
