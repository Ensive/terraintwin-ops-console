/** CDP counts real component invocations in an isolated development R3F/WebGL scene. */
import { chromium } from '@playwright/test'
import { createHash } from 'node:crypto'
import { writeFile } from 'node:fs/promises'
import { createServer } from 'vite'

const entry = '/terrain-scene-probe.js'
const moduleSource = `
import React from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import TerrainScene from '/src/views/TerrainScene.tsx'
const site = await (await fetch('/site/site.json')).json()
const client = new QueryClient(), root = createRoot(document.getElementById('root'))
const select = () => {}
const finding = { id: 'crack', position: site.route[2] }
const assets = Object.fromEntries(site.assets.map((a, i) => [a.id, {
  id: a.id, position: site.route[i].slice(), originHeight: i ? 6 : 32, heading: 45,
}]))
function render() {
  root.render(React.createElement(QueryClientProvider, {client}, React.createElement(TerrainScene, {
    site, route: site.route, assets: structuredClone(assets), findings: structuredClone([finding]),
    selected: 'ugv-01', findingId: null, onFinding: select, onAsset: select,
  })))
}
window.advancePose = (id) => {
  if (id) assets[id].position[0] += 0.00005
  render()
}
render()
`
const fixture = {
  name: 'scene-render-count-fixture',
  resolveId(id) {
    return id === entry ? id : null
  },
  load(id) {
    return id === entry ? moduleSource : null
  },
  configureServer(server) {
    server.middlewares.use('/probe', async (_req, res) => {
      res.setHeader('content-type', 'text/html')
      res.end(
        await server.transformIndexHtml(
          '/probe',
          `
        <style>.terrain-scene{width:800px;height:520px}</style>
        <div id="root"></div><script type="module" src="${entry}"></script>`,
        ),
      )
    })
  },
}
const server = await createServer({
  plugins: [fixture],
  server: { host: '127.0.0.1', port: 0, open: false, hmr: false },
  logLevel: 'error',
})
let browser
try {
  await server.listen()
  browser = await chromium.launch({ channel: 'chrome', headless: true })
  const page = await browser.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Profiler.enable')
  await cdp.send('Profiler.startPreciseCoverage', { callCount: true, detailed: false })
  await page.goto('http://127.0.0.1:' + server.httpServer.address().port + '/probe')
  await page.waitForFunction(() => window.__terrainGPU?.().calls > 0)
  async function frames() {
    await page.evaluate(
      () =>
        new Promise((resolve) => {
          requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve)))
        }),
    )
  }
  async function counts() {
    const { result } = await cdp.send('Profiler.takePreciseCoverage')
    const functions = result.flatMap((s) =>
      s.url.includes('/src/views/TerrainScene.tsx') ? s.functions : [],
    )
    const names = [
      'AssetMesh',
      'FindingMesh',
      'RoutePath',
      'Surface',
      'Orbit',
      'Measurement',
      'Edge',
      'TerrainScene',
    ]
    return Object.fromEntries(
      names.map((name) => [
        name,
        functions
          .filter((f) => new RegExp('^' + name + '[0-9]*$').test(f.functionName))
          .reduce((n, f) => n + f.ranges[0].count, 0),
      ]),
    )
  }
  await frames()
  const mounted = await counts()
  // Texture loading can retry the initial suspended render. Count only settled updates below.
  if (mounted.AssetMesh < 2 || mounted.FindingMesh < 1 || mounted.Surface < 1)
    throw Error('Could not identify initial scene component functions: ' + JSON.stringify(mounted))
  const measurements = {}
  const canvas = page.locator('canvas')
  async function pixels() {
    return createHash('sha256')
      .update(await canvas.screenshot())
      .digest('hex')
  }
  let previousPixels = await pixels()
  for (const id of ['uav-01', 'ugv-01', null]) {
    const updates = 8
    for (let i = 0; i < updates; i++) {
      await page.evaluate((asset) => window.advancePose(asset), id)
      await frames()
    }
    const calls = await counts()
    const newPixels = await pixels()
    const pixelsChanged = newPixels !== previousPixels
    measurements[id ?? 'unchanged'] = { updates, calls, pixelsChanged }
    if (pixelsChanged !== Boolean(id)) throw Error('Unexpected mesh display change: ' + id)
    previousPixels = newPixels
    if (
      calls.AssetMesh !== (id ? updates : 0) ||
      calls.TerrainScene !== updates ||
      ['RoutePath', 'Surface', 'Orbit', 'FindingMesh', 'Measurement', 'Edge'].some((k) => calls[k] !== 0)
    )
      throw Error('Unexpected mesh or static scene rerender: ' + JSON.stringify({ id, calls }))
  }
  if (errors.length) throw Error(errors.join('\n'))
  await writeFile(
    '../../docs/evidence/scene-selectivity.json',
    JSON.stringify(
      {
        browser: browser.version(),
        mode: 'Vite development, actual headless WebGL, CDP precise function coverage',
        viewport: page.viewportSize(),
        mounted,
        measurements,
        errors,
      },
      null,
      2,
    ) + '\n',
  )
  console.log(JSON.stringify(measurements))
} finally {
  await browser?.close()
  await server.close()
}
