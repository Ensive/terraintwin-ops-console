import { chromium } from '@playwright/test'
import { writeFile, mkdir } from 'node:fs/promises'
import os from 'node:os'
const url = process.env.DEMO_URL || 'http://127.0.0.1:4180'
const out = process.env.RESOURCE_REPORT || '../../docs/evidence/resource-cycles.json'
const snapshots = process.env.HEAP_DIR
const n = Number(process.env.CYCLES || 32)
const browser = await chromium.launch({
  channel: 'chrome',
  headless: process.env.HEADED !== '1',
  args: ['--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding'],
})
const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, deviceScaleFactor: 1 })
const http = page.request,
  cdp = await page.context().newCDPSession(page)
const errors = []
page.on('pageerror', (e) => errors.push(String(e)))
async function heap(label) {
  if (!snapshots) return
  await mkdir(snapshots, { recursive: true })
  const chunks = [],
    onChunk = (e) => chunks.push(e.chunk)
  cdp.on('HeapProfiler.addHeapSnapshotChunk', onChunk)
  try {
    await cdp.send('HeapProfiler.takeHeapSnapshot', { reportProgress: false })
  } finally {
    cdp.off('HeapProfiler.addHeapSnapshotChunk', onChunk)
  }
  await writeFile(snapshots + '/' + label + '.heapsnapshot', chunks.join(''))
}
async function globals() {
  const result = {}
  for (const name of ['window', 'document']) {
    const { result: remote } = await cdp.send('Runtime.evaluate', {
      expression: name,
      objectGroup: 'listeners',
    })
    const listeners = await cdp.send('DOMDebugger.getEventListeners', { objectId: remote.objectId, depth: 0 })
    const types = {}
    for (const event of listeners.listeners) types[event.type] = (types[event.type] || 0) + 1
    result[name] = types
  }
  await cdp.send('Runtime.releaseObjectGroup', { objectGroup: 'listeners' })
  return result
}
try {
  await http.post(url + '/api/session', { data: { role: 'viewer' } })
  const missions = await (await http.get(url + '/api/missions')).json()
  let run
  for (const m of missions.slice().reverse()) {
    const runs = await (await http.get(url + '/api/missions/' + m.id + '/runs')).json()
    run = runs.find((r) => ['aborted', 'completed'].includes(r.state) && r.cursor > 10)
    if (run) break
  }
  if (!run) throw Error('An existing terminal recording is required')
  await page.goto(url + '/missions/' + run.mission_id + '?view=replay&run=' + run.id)
  const slider = page.getByRole('slider', { name: 'Replay time' })
  await slider.waitFor()
  await slider.fill(String(Math.floor(Number(await slider.getAttribute('max')) / 100) * 50))
  const measurements = []
  for (let i = 0; i < n; i++) {
    await page.getByRole('button', { name: process.env.SPLIT === '1' ? 'Split' : '3D', exact: true }).click()
    await page.waitForFunction(() => window.__terrainGPU?.().calls > 0)
    await page.waitForTimeout(500)
    const loaded = await page.evaluate(() => {
      const canvas = document.querySelector('.terrain-scene canvas')
      const context = canvas.getContext('webgl2')
      window.__observedContexts ??= []
      window.__observedContexts.push(new WeakRef(context))
      return window.__terrainGPU()
    })
    await page.getByRole('button', { name: '2D', exact: true }).click()
    await page.waitForFunction(() => !window.__terrainGPU)
    await page.waitForTimeout(1400)
    await cdp.send('HeapProfiler.collectGarbage')
    const usage = await cdp.send('Runtime.getHeapUsage')
    const dom = await cdp.send('Memory.getDOMCounters')
    const retiredContexts = await page.evaluate(() => {
      const contexts = window.__observedContexts.map((ref) => ref.deref()).filter(Boolean)
      return {
        collected: window.__observedContexts.length - contexts.length,
        alive: contexts.filter((gl) => !gl.isContextLost()).length,
        lost: contexts.filter((gl) => gl.isContextLost()).length,
      }
    })
    measurements.push({ cycle: i + 1, loaded, retiredContexts, ...usage, ...dom })
    if (i === 1 || i === Math.floor(n / 2) - 1 || i === n - 1) {
      measurements.at(-1).globalListeners = await globals()
      await heap('cycle-' + (i + 1))
    }
    console.log(i + 1, usage.usedSize, usage.backingStorageSize, dom.nodes, dom.jsEventListeners)
  }
  const report = {
    browser: browser.version(),
    hardware: os.cpus()[0].model,
    headed: process.env.HEADED === '1',
    viewport: '1440x960 DPR 1',
    mode: 'frozen recorded event-time history',
    run: run.id,
    url,
    measurements,
    errors,
  }
  await writeFile(out, JSON.stringify(report, null, 2))
  const first = measurements[1],
    last = measurements.at(-1)
  if (
    errors.length ||
    last.retiredContexts.alive ||
    last.backingStorageSize - first.backingStorageSize > 200000 ||
    (last.globalListeners.document.keydown ?? 0) > (first.globalListeners.document.keydown ?? 0)
  )
    throw Error(
      'A released WebGL context, terrain allocation or keyboard listener remained after the view cycles',
    )
} finally {
  await browser.close()
}
