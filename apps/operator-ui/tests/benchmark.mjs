import { chromium } from '@playwright/test'
import { build } from 'esbuild'
import { eventValidatorAlias } from '../build/event-validator.mjs'
import { writeFile, mkdir } from 'node:fs/promises'
import os from 'node:os'
const { outputFiles } = await build({
  alias: eventValidatorAlias(),
  entryPoints: ['tests/processing.ts'],
  bundle: true,
  format: 'iife',
  globalName: 'tt',
  minify: true,
  write: false,
})
const source = outputFiles[0].text
const browser = await chromium.launch({
  channel: process.env.CHROME_CHANNEL || 'chrome',
  headless: true,
  args: ['--disable-background-timer-throttling', '--disable-renderer-backgrounding'],
})
const out = process.env.BENCH_DIR || '../../docs/evidence'
await mkdir(out, { recursive: true })
async function run([assets, rate, seconds], worker) {
  const page = await browser.newPage()
  await page.route('http://workload.local/**', (route) =>
    route.fulfill({
      contentType: 'text/html',
      body: '<!doctype html><title>Pipeline workload</title>',
    }),
  )
  await page.goto('http://workload.local/')
  await page.addScriptTag({ content: source })
  const result = await page.evaluate(
    async ({ source, assets, rate, seconds, worker }) => {
      const url = URL.createObjectURL(
        new Blob([source, ';onmessage=e=>postMessage(tt.processBatch(e.data))'], { type: 'text/javascript' }),
      )
      const thread = worker ? new Worker(url) : null,
        latencies = [],
        frames = []
      let cursor = 0,
        last = performance.now(),
        active = true,
        raf = 0,
        retained = 0
      function frame(t) {
        frames.push(t - last)
        last = t
        if (active) raf = requestAnimationFrame(frame)
      }
      raf = requestAnimationFrame(frame)
      const begin = performance.now()
      const samples = seconds * 10
      for (let i = 0; i < samples; i++) {
        const target = begin + 100 * i
        await new Promise((resolve) => setTimeout(resolve, Math.max(0, target - performance.now())))
        const batch = window.tt.generate(cursor, (assets * rate) / 10, assets, rate)
        const start = performance.now()
        const result = thread
          ? await new Promise((resolve) => {
              thread.onmessage = (e) => resolve(e.data)
              thread.postMessage(batch)
            })
          : window.tt.processBatch(batch)
        latencies.push(performance.now() - start)
        retained = result.retained
        cursor += batch.length
      }
      active = false
      cancelAnimationFrame(raf)
      thread?.terminate()
      URL.revokeObjectURL(url)
      const p95 = (a) => a.sort((a, b) => a - b)[Math.floor(0.95 * a.length)]
      return {
        assets,
        rate,
        seconds,
        worker,
        received: cursor,
        retained,
        samples,
        elapsedMs: performance.now() - begin,
        processingP95Ms: p95(latencies),
        frameP95Ms: p95(frames),
      }
    },
    { source, assets, rate, seconds, worker },
  )
  await page.close()
  return result
}
try {
  const quick = process.argv.includes('--short')
  const profiles = quick
    ? [[2, 20, 5]]
    : [
        [2, 20, 30],
        [10, 10, 600],
        [100, 20, 60],
      ]
  const results = []
  for (const profile of profiles) {
    for (const worker of [true, false]) {
      const result = await run(profile, worker)
      results.push(result)
      console.log(JSON.stringify(result))
      await writeFile(
        out + '/processing' + (quick ? '-short' : '') + '.json',
        JSON.stringify(
          {
            hardware: os.cpus()[0].model,
            logicalCores: os.cpus().length,
            memory: os.totalmem(),
            browser: browser.version(),
            headless: true,
            scope: 'isolated production-bundled schema/retention pipeline, no map or GPU scene',
            results,
          },
          null,
          2,
        ),
      )
    }
  }
  const page = await browser.newPage()
  await page.addScriptTag({ content: source })
  const p95 = await page.evaluate(() => window.tt.warmSeek())
  await writeFile(
    out + '/seek.json',
    JSON.stringify(
      {
        browser: browser.version(),
        events: 100000,
        seeks: 200,
        p95Ms: p95,
        condition: 'headless, in-memory indexed history, domain reconstruction',
      },
      null,
      2,
    ),
  )
} finally {
  await browser.close()
}
