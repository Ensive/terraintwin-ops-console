import { chromium } from '@playwright/test'
import os from 'node:os'
import { mkdir, writeFile } from 'node:fs/promises'
import { gzipSync } from 'node:zlib'
const label = process.env.PROFILE_LABEL
const url = process.env.DEMO_URL || 'http://127.0.0.1:4180'
const out = '../../docs/evidence',
  headed = process.argv.includes('--headed')
await mkdir(out, { recursive: true })
const browser = await chromium.launch({
  channel: 'chrome',
  headless: !headed,
  args: ['--disable-backgrounding-occluded-windows', '--disable-renderer-backgrounding'],
})
const page = await browser.newPage({ viewport: { width: 1440, height: 960 }, deviceScaleFactor: 1 })
const errors = []
page.on('pageerror', (err) => errors.push(String(err)))
const cdp = await page.context().newCDPSession(page)
function stats(values) {
  const a = [...values].sort((a, b) => a - b)
  return {
    n: a.length,
    p50: a[Math.floor(a.length * 0.5)],
    p95: a[Math.floor(a.length * 0.95)],
    max: a.at(-1),
  }
}
try {
  const http = page.request
  await http.post(url + '/api/session', { data: { role: 'operator' } })
  const mission = await (
    await http.post(url + '/api/missions', { data: { name: 'Riverside Bridge' } })
  ).json()
  const run = await (await http.post(url + '/api/missions/' + mission.id + '/runs', { data: {} })).json()
  await page.goto(url + '/missions/' + mission.id + '?profile=1')
  await page.getByRole('button', { name: 'Start simulation', exact: true }).click()
  await page.getByRole('button', { name: 'Hold simulation', exact: true }).waitFor()
  await page.getByText('Stream connected', { exact: true }).waitFor()
  const modes = {}
  await cdp.send('Tracing.start', {
    categories: 'devtools.timeline,blink.user_timing,v8',
    transferMode: 'ReturnAsStream',
  })
  for (const mode of ['2D', '3D', 'Split']) {
    await page.getByRole('button', { name: mode, exact: true }).click()
    if (mode !== '2D') await page.locator('.terrain-scene canvas').waitFor()
    await page.waitForTimeout(1200)
    const result = await page.evaluate(async () => {
      const frame = [],
        clicks = [],
        long = [],
        profile = window.__terrainProfile
      profile.receiveToFrame.length = 0
      profile.commits.length = 0
      const observer = new PerformanceObserver((list) =>
        long.push(...list.getEntries().map((e) => e.duration)),
      )
      observer.observe({ entryTypes: ['longtask'] })
      let stop = false,
        t = performance.now()
      function draw(now) {
        frame.push(now - t)
        t = now
        if (!stop) requestAnimationFrame(draw)
      }
      requestAnimationFrame(draw)
      for (let i = 0; i < 32; i++) {
        const button = document.querySelector('.asset-card[aria-pressed="false"]')
        const name = button.textContent
        const begin = performance.now()
        button.click()
        do {
          await new Promise((resolve) => requestAnimationFrame(resolve))
          if (performance.now() - begin > 2000) throw new Error('Selection timeout for ' + name)
        } while (document.querySelector('.asset-card[aria-pressed="true"]')?.textContent !== name)
        await new Promise((resolve) => requestAnimationFrame(resolve))
        clicks.push(performance.now() - begin)
        await new Promise((resolve) => setTimeout(resolve, 200))
      }
      stop = true
      observer.disconnect()
      return {
        frame,
        clicks,
        long,
        receive: profile.receiveToFrame.slice(),
        commits: profile.commits.slice(),
      }
    })
    modes[mode] = {
      frames: stats(result.frame),
      selection: stats(result.clicks),
      receiveToFrame: stats(result.receive),
      reactCommits: stats(result.commits),
      longTasks: stats(result.long),
    }
  }
  const done = new Promise((resolve) => cdp.once('Tracing.tracingComplete', resolve))
  await cdp.send('Tracing.end')
  const { stream } = await done,
    chunks = []
  let more = true
  while (more) {
    const r = await cdp.send('IO.read', { handle: stream })
    chunks.push(Buffer.from(r.data, r.base64Encoded ? 'base64' : 'utf8'))
    more = !r.eof
  }
  await cdp.send('IO.close', { handle: stream })
  await writeFile(
    out + '/render-' + (label || (headed ? 'headed' : 'headless')) + '.json.gz',
    gzipSync(Buffer.concat(chunks)),
  )
  await page.screenshot({ path: out + '/split.png', fullPage: true })
  const cycles = []
  await page.getByRole('button', { name: 'Mission replay', exact: true }).click()
  await page.getByRole('slider', { name: 'Replay time' }).waitFor()
  await page.getByRole('button', { name: 'Next finding', exact: true }).click()
  await page.screenshot({ path: out + '/replay.png', fullPage: true })
  for (let i = 0; i < 10; i++) {
    await page.getByRole('button', { name: '3D', exact: true }).click()
    await page.locator('.terrain-scene canvas').waitFor()
    await page.waitForTimeout(1000)
    const gpu = await page.evaluate(() => window.__terrainGPU?.() ?? null)
    await page.getByRole('button', { name: '2D', exact: true }).click()
    await page.waitForTimeout(1500)
    await cdp.send('HeapProfiler.collectGarbage')
    cycles.push({
      gpu,
      unmounted: await page.evaluate(() => !window.__terrainGPU),
      ...(await cdp.send('Runtime.getHeapUsage')),
      ...(await cdp.send('Memory.getDOMCounters')),
    })
  }
  await page.getByRole('button', { name: 'Return to live', exact: true }).click()
  await page.getByText('Stream connected', { exact: true }).waitFor()
  await page.screenshot({ path: out + '/overview.png', fullPage: true })
  await page.getByRole('button', { name: 'Diagnostics', exact: true }).click()
  await page.screenshot({ path: out + '/diagnostics.png', fullPage: true })
  await page.getByRole('button', { name: 'Mission overview', exact: true }).click()
  for (const [name, width, height] of [
    ['tablet', 800, 1024],
    ['mobile', 390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    await page.waitForTimeout(300)
    await page.screenshot({ path: out + '/' + name + '.png', fullPage: true })
    if (await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth))
      throw new Error(name + ' has horizontal overflow')
  }
  const latest = await (await http.get(url + '/api/runs/' + run.id)).json()
  const session = await (await http.post(url + '/api/session/mode', { data: { mode: 'live' } })).json()
  await http.post(url + '/api/runs/' + run.id + '/commands', {
    data: {
      action: 'abort',
      session_epoch: session.epoch,
      expected_version: latest.control_version,
      expires_at: new Date(Date.now() + 15000).toISOString(),
      mode: 'live',
      idempotency_key: crypto.randomUUID(),
    },
  })
  const evidence = {
    hardware: os.cpus()[0].model,
    ram: os.totalmem(),
    browser: browser.version(),
    headed,
    viewport: '1440x960 DPR 1',
    url,
    run: run.id,
    modes,
    cycles,
    errors,
  }
  await writeFile(
    out + '/render-' + (label || (headed ? 'headed' : 'headless')) + '.json',
    JSON.stringify(evidence, null, 2),
  )
  console.log(JSON.stringify({ modes, errors }))
} finally {
  await browser.close()
}
