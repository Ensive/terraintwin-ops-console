import { Index, emptyFrame, type Recorded } from './model'
import { readCache, writeCache } from './cache'
import { canonical } from './validate'
import { SourceSequences } from './sequences'
import { canUseDownloadedHistory } from './network'
let allowCache = true
let sequences = new SourceSequences()
let displayBacklog = 0

let id = '',
  live = new Index(true),
  history: Index | null = null,
  frame = emptyFrame(),
  socket: WebSocket | null = null
let generation = 0,
  loadGeneration = 0,
  backoff = 0,
  retry: ReturnType<typeof setTimeout> | undefined
let liveTime = 0,
  lastPaint = 0,
  lastTick = performance.now(),
  pendingPaint = false,
  dirty = true,
  lastMessage = 0
let batchReceived = 0
let poseUpdates = 0,
  requestController = new AbortController()
function emit(force = false) {
  const now = performance.now()
  if (pendingPaint && !force) return
  const replay = frame.mode === 'replay',
    index = replay ? history : live
  if (!index) return
  const ms = replay ? frame.timeMs : liveTime
  const start = performance.now()
  Object.assign(frame, index.at(ms, replay ? undefined : performance.timeOrigin + now))
  frame.timeMs = ms
  frame.durationMs = index.duration
  frame.metrics.workerMs = performance.now() - start
  frame.metrics.coalesced += Math.max(0, poseUpdates - Object.keys(frame.assets).length)
  frame.metrics.queuedForDisplay = displayBacklog
  displayBacklog = 0
  poseUpdates = 0
  pendingPaint = true
  dirty = false
  lastPaint = now
  frame.receivedAt = batchReceived || undefined
  batchReceived = 0
  postMessage({ kind: 'frame', frame })
}
function waitForRetry(ms: number, signal: AbortSignal) {
  signal.throwIfAborted()
  return new Promise<void>((resolve, reject) => {
    function cancel() {
      clearTimeout(timer)
      reject(signal.reason)
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', cancel)
      resolve()
    }, ms)
    signal.addEventListener('abort', cancel, { once: true })
  })
}
function retryDelay(header: string | null, attempt: number) {
  if (header && /^\d+$/.test(header)) return Number(header) * 1000
  const date = header ? Date.parse(header) : NaN
  return Number.isFinite(date) ? Math.max(0, date - Date.now()) : 1000 * 2 ** attempt
}
async function json(path: string, signal: AbortSignal, retries = 0) {
  const url = '/api/runs/' + encodeURIComponent(id) + path
  for (let attempt = 0; ; attempt++) {
    const result = await fetch(url, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(12000)]),
      credentials: 'same-origin',
      cache: 'no-store',
    })
    if (result.ok) return result.json()
    const error = Object.assign(new Error('History service returned ' + result.status), { status: result.status })
    if (result.status !== 429 || attempt >= retries) throw error
    const delay = retryDelay(result.headers.get('Retry-After'), attempt)
    // Surface long throttles so the operator can try again later. Never start
    // before the server allows it, or carry a pending read into another session.
    if (delay > 10000) throw error
    await result.body?.cancel()
    await waitForRetry(delay, signal)
  }
}
function ingest(e: unknown, fromSnapshot = false) {
  if (!canonical(e, id)) {
    frame.metrics.invalid++
    frame.error = 'An invalid canonical record was omitted'
    return
  }
  if (!fromSnapshot) sequences.track(e)
  frame.metrics.sourceJumps = sequences.jumps
  frame.metrics.reordered = sequences.reordered
  displayBacklog++
  live.add(e)
  liveTime = Math.max(liveTime, e.sim_time_ms)
  if (e.type === 'gap') frame.metrics.gaps++
  if (e.type === 'pose') poseUpdates++
}
function closeConnection() {
  generation++
  clearTimeout(retry)
  requestController.abort()
  requestController = new AbortController()
  if (socket) {
    socket.onclose = null
    socket.onmessage = null
    socket.close()
    socket = null
  }
}
function schedule() {
  frame.stream = 'disconnected'
  dirty = true
  frame.metrics.reconnects++
  const delay = Math.min(10000, 300 * 2 ** Math.min(6, backoff++)) * (0.8 + Math.random() * 0.4)
  retry = setTimeout(() => void connect(false), delay)
}
async function connect(fresh = true) {
  closeConnection()
  if (frame.mode === 'replay') return
  const gen = generation
  frame.stream = 'connecting'
  dirty = true
  try {
    if (fresh || frame.metrics.cursor === 0) {
      const snapshot = await json('/snapshot', requestController.signal)
      if (gen !== generation) return
      live = new Index(true)
      sequences = new SourceSequences()
      liveTime = snapshot.run.sim_time_ms
      frame.metrics.gaps = 0
      for (const e of [...snapshot.assets, ...snapshot.events]) ingest(e, true)
      frame.metrics.cursor = snapshot.cursor
      frame.error = null
      dirty = true
    }
    const url = new URL('/api/runs/' + encodeURIComponent(id) + '/stream', location.href)
    url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
    url.searchParams.set('after', String(frame.metrics.cursor))
    socket = new WebSocket(url)
    lastMessage = performance.now()
    socket.onopen = () => {
      if (gen === generation) {
        backoff = 0
        frame.stream = 'connected'
        dirty = true
      }
    }
    socket.onmessage = ({ data }) => {
      if (gen !== generation) return
      lastMessage = performance.now()
      try {
        if (typeof data !== 'string' || data.length > 2000000)
          throw new Error('Stream frame exceeds the display bound')
        const message = JSON.parse(data)
        if (message.kind === 'resync') {
          void connect()
          return
        }
        if (message.kind === 'heartbeat') return
        if (message.kind !== 'events' || !Array.isArray(message.events) || message.events.length > 1024)
          throw new Error('Invalid event batch')
        if (!batchReceived) batchReceived = performance.timeOrigin + performance.now()
        for (const e of message.events) {
          if (!Number.isSafeInteger(e?.cursor) || e.cursor !== frame.metrics.cursor + 1) {
            void connect()
            return
          }
          ingest(e)
          frame.metrics.cursor = e.cursor
          frame.metrics.received++
        }
        dirty = true
      } catch (err) {
        frame.metrics.invalid++
        frame.error = String(err)
        dirty = true
        socket?.close()
      }
    }
    socket.onclose = (e) => {
      if (gen !== generation) return
      if ([1008, 4401, 4403].includes(e.code)) {
        frame.stream = 'denied'
        dirty = true
      } else schedule()
    }
  } catch (err) {
    if (gen !== generation) return
    frame.error = String(err)
    if ([401, 403, 404].includes((err as { status: number }).status)) {
      frame.stream = 'denied'
      dirty = true
    } else schedule()
  }
}
let historyRequest = new AbortController()
function installRecording(events: unknown[], revision: number, startMs: number, note: string | null) {
  if (!Number.isSafeInteger(revision) || events.length !== revision || revision > 200000)
    throw new Error('Invalid recording length')
  const index = new Index()
  for (const [i, event] of events.entries()) {
    if (!canonical(event, id) || event.cursor !== i + 1) throw new Error('Invalid recording event')
    index.add(event)
  }
  index.finalize()
  history = index
  frame.replayRevision = revision
  frame.replayFindingIds = index.activity.filter((e) => e.type === 'observation').map((e) => e.event_id)
  closeConnection()
  frame.mode = 'replay'
  frame.stream = 'disconnected'
  frame.timeMs = Math.max(0, Math.min(startMs, index.duration))
  frame.playing = false
  frame.speed = 1
  frame.metrics.cursor = revision
  frame.metrics.cacheEvents = events.length
  frame.metrics.gaps = index.activity.filter((e) => e.type === 'gap').length
  frame.error = note
  emit(true)
}

async function loadBundled(url: string, revision: number, startMs: number) {
  try {
    const response = await fetch(url)
    if (!response.ok) throw new Error('The preview recording could not be downloaded')
    const events: unknown = await response.json()
    if (!Array.isArray(events)) throw new Error('Invalid preview recording')
    installRecording(events, revision, startMs, null)
  } catch (error) {
    frame.error = String(error)
    frame.stream = 'disconnected'
    emit(true)
  }
}
async function load(token: number) {
  historyRequest.abort()
  historyRequest = new AbortController()
  const signal = historyRequest.signal,
    seq = ++loadGeneration
  try {
    let events: Recorded[] = [],
      revision = 0,
      cacheNote: string | null = null
    const cached = allowCache ? await readCache(id).catch(() => undefined) : undefined
    try {
      const snapshot = await json('/snapshot', signal, 3)
      revision = snapshot.revision
      if (cached?.revision === revision) events = cached.events
      else {
        let after = 0
        while (after < revision) {
          const page = await json('/events?limit=500&after=' + after + '&revision=' + revision, signal, 3)
          if (!page.events.length || page.cursor <= after || page.revision !== revision)
            throw new Error('Recording pagination is inconsistent')
          for (const e of page.events) {
            if (!canonical(e, id) || e.cursor !== after + 1)
              throw new Error('Recording has an invalid or missing record')
            events.push(e)
            after = e.cursor
          }
          if (events.length > 200000) throw new Error('Recording exceeds local replay limit')
        }
        try {
          if (allowCache) await writeCache({
            run: id,
            revision,
            schema: 1,
            saved: Date.now(),
            events,
          })
        } catch {
          cacheNote = 'Browser storage unavailable · replay in memory'
        }
      }
    } catch (err) {
      if (!canUseDownloadedHistory(err) || !cached) throw err
      events = cached.events
      revision = cached.revision
      cacheNote = 'Offline · cached revision ' + revision
    }
    if (seq !== loadGeneration) throw new Error('Recording request superseded')
    installRecording(events, revision, 0, cacheNote)
    postMessage({ kind: 'done', token })
  } catch (err) {
    postMessage({ kind: 'done', token, error: String(err) })
  }
}
self.onmessage = ({ data }) => {
  switch (data.kind) {
    case 'painted':
      pendingPaint = false
      break
    case 'init':
      id = data.id
      allowCache = data.allowCache !== false
      if (data.recording) void loadBundled(data.recording.url, data.recording.revision, data.recording.startMs)
      else void connect()
      break
    case 'disconnect':
      closeConnection()
      frame.stream = 'disconnected'
      dirty = true
      break
    case 'connect':
      void connect(false)
      break
    case 'load':
      void load(data.token)
      break
    case 'seek':
      if (history && frame.mode === 'replay') {
        frame.timeMs = Math.max(0, Math.min(history.duration, data.timeMs))
        lastTick = performance.now()
        dirty = true
      }
      break
    case 'play':
      if (frame.mode === 'replay') {
        frame.speed = Math.max(0.25, Math.min(16, data.speed))
        frame.playing = true
        lastTick = performance.now()
        dirty = true
      }
      break
    case 'pause':
      frame.playing = false
      dirty = true
      break
    case 'live':
      loadGeneration++
      historyRequest.abort()
      history = null
      frame = emptyFrame()
      live = new Index(true)
      liveTime = 0
      emit(true)
      void connect()
      break
  }
}
setInterval(() => {
  const now = performance.now()
  if (frame.mode === 'replay' && history && frame.playing) {
    frame.timeMs = Math.min(history.duration, frame.timeMs + (now - lastTick) * frame.speed)
    if (frame.timeMs >= history.duration) frame.playing = false
    dirty = true
  }
  if (socket?.readyState === WebSocket.OPEN && now - lastMessage > 15000) socket.close()
  if (dirty || (frame.mode === 'live' && now - lastPaint > 750)) emit()
  lastTick = now
}, 80)
