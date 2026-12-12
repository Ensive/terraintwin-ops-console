import { useEffect, useLayoutEffect, useSyncExternalStore } from 'react'
import { emptyFrame, type Frame } from './model'
export type { Frame, Asset, Entry } from './model'
let frame = emptyFrame(),
  worker: Worker | undefined,
  active: string | null = null,
  refs = 0
const inactiveFrame = emptyFrame()
const listeners = new Set<() => void>()
const pending = new Map<number, { resolve: () => void; reject: (err: Error) => void }>()
let token = 0
function publish(next: Frame) {
  if (
    next.timeline.length === frame.timeline.length &&
    next.timeline.every((e, i) => e.id === frame.timeline[i]?.id)
  ) {
    next.timeline = frame.timeline
  }
  frame = next
  for (const listener of listeners) listener()
}
function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => {
    listeners.delete(listener)
  }
}
function stop() {
  worker?.terminate()
  worker = undefined
  active = null
  for (const p of pending.values()) p.reject(new Error('Mission changed'))
  pending.clear()
  publish(emptyFrame())
}
interface BundledRecording {
  url: string
  revision: number
  startMs: number
}
function start(id: string, recording?: BundledRecording, allowCache = true) {
  stop()
  active = id
  worker = new Worker(new URL('./telemetry.worker.ts', import.meta.url), {
    type: 'module',
  })
  worker.onmessage = ({ data }) => {
    if (data.kind === 'frame') {
      publish(data.frame)
      worker?.postMessage({ kind: 'painted' })
    }
    if (data.kind === 'done') {
      const p = pending.get(data.token)
      pending.delete(data.token)
      if (data.error) p?.reject(new Error(data.error))
      else p?.resolve()
    }
  }
  worker.onerror = () =>
    publish({
      ...frame,
      stream: 'disconnected',
      error: 'Telemetry processor failed',
    })
  worker.postMessage({ kind: 'init', id, recording, allowCache })
}
export function useTelemetry(runId: string | null, recording?: BundledRecording, allowCache = true) {
  useEffect(() => {
    if (!runId) return
    if (active !== runId) start(runId, recording, allowCache)
    refs++
    return () => {
      if (--refs === 0) stop()
    }
  }, [runId, recording, allowCache])
  const current = useSyncExternalStore(subscribe, () => (active === runId ? frame : inactiveFrame))
  useLayoutEffect(() => {
    if (!current.receivedAt || !window.__terrainProfile) return
    const received = current.receivedAt
    const raf = requestAnimationFrame(() => {
      const sample = performance.timeOrigin + performance.now() - received
      const timings = window.__terrainProfile!.receiveToFrame
      timings.push(sample)
      if (timings.length > 2048) timings.shift()
    })
    return () => cancelAnimationFrame(raf)
  }, [current])
  return current
}
export function setReplay(timeMs: number) {
  worker?.postMessage({ kind: 'seek', timeMs })
}
export function playReplay(speed: number) {
  worker?.postMessage({ kind: 'play', speed })
}
export function pauseReplay() {
  worker?.postMessage({ kind: 'pause' })
}
export function returnLive() {
  worker?.postMessage({ kind: 'live' })
}
export function reconnectStream() {
  worker?.postMessage({ kind: 'connect' })
}
export function pauseStream() {
  worker?.postMessage({ kind: 'disconnect' })
}
export function loadReplay(runId: string): Promise<void> {
  if (!worker || active !== runId) return Promise.reject(new Error('Select an active run'))
  const n = ++token
  return new Promise((resolve, reject) => {
    pending.set(n, { resolve, reject })
    worker!.postMessage({ kind: 'load', token: n })
  })
}
