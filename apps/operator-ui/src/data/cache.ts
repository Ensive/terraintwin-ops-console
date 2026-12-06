import type { Recorded } from './model'

interface Recording {
  run: string
  revision: number
  schema: 1
  saved: number
  events: Recorded[]
}
type Manifest = Omit<Recording, 'events'> & { parts: number; bytes: number }
const budgetBytes = 64 * 1024 * 1024
const segmentEvents = 500
function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open('terraintwin-history-v2', 1)
    req.onupgradeneeded = () => {
      req.result.createObjectStore('coverage', { keyPath: 'run' })
      req.result.createObjectStore('segments')
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}
function key(m: Manifest, part: number) {
  return [m.run, m.schema, m.revision, part]
}
export async function readCache(run: string): Promise<Recording | undefined> {
  const db = await open()
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(['coverage', 'segments'])
      const req = tx.objectStore('coverage').get(run)
      const parts: Recorded[][] = []
      let manifest: Manifest | undefined
      req.onsuccess = () => {
        if (req.result?.schema !== 1) return
        manifest = req.result as Manifest
        for (let i = 0; i < manifest.parts; i++) {
          const segment = tx.objectStore('segments').get(key(manifest, i))
          segment.onsuccess = () => {
            if (!Array.isArray(segment.result)) tx.abort()
            else parts[i] = segment.result
          }
        }
      }
      tx.onabort = () => reject(tx.error ?? new Error('Incomplete cached recording'))
      tx.oncomplete = () => resolve(manifest ? { ...manifest, events: parts.flat() } : undefined)
    })
  } finally {
    db.close()
  }
}
export async function writeCache(record: Recording) {
  const { events, ...base } = record
  const bytes = new TextEncoder().encode(JSON.stringify(events)).byteLength
  if (bytes > budgetBytes) throw new Error('Recording exceeds local cache budget')
  const manifest: Manifest = {
    ...base,
    parts: Math.ceil(events.length / segmentEvents),
    bytes,
  }
  const db = await open()
  try {
    await new Promise<void>((resolve, reject) => {
      // One transaction publishes all segments together with their coverage revision.
      const tx = db.transaction(['coverage', 'segments'], 'readwrite')
      const coverage = tx.objectStore('coverage'),
        segments = tx.objectStore('segments')
      const req = coverage.getAll()
      req.onsuccess = () => {
        const old = (req.result as Manifest[]).sort((a, b) => a.saved - b.saved)
        let total = bytes + old.filter((m) => m.run !== record.run).reduce((n, m) => n + m.bytes, 0)
        for (const m of old) {
          if (m.run !== record.run && total <= budgetBytes) continue
          for (let i = 0; i < m.parts; i++) segments.delete(key(m, i))
          coverage.delete(m.run)
          if (m.run !== record.run) total -= m.bytes
        }
        for (let i = 0; i < manifest.parts; i++)
          segments.put(events.slice(i * segmentEvents, (i + 1) * segmentEvents), key(manifest, i))
        coverage.put(manifest)
      }
      tx.oncomplete = () => resolve()
      tx.onabort = () => reject(tx.error)
    })
  } finally {
    db.close()
  }
}
