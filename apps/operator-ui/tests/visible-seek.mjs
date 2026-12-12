// Only the isolated local Compose project. Insert canonical synthetic poses in a
// new terminal recording so neither simulator nor an operator can mutate it.
import { chromium } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import os from 'node:os'
const project = process.env.DEMO_PROJECT ?? 'terrain-delivery'
if (!/^terrain-(delivery|bench[a-z0-9-]*)$/.test(project)) throw Error('Use an isolated benchmark project')
const compose = ['compose', '-f', '../../compose.yaml', '-p', project]
const host = execFileSync('docker', [...compose, 'port', 'web', '80'], { encoding: 'utf8' }).trim()
if (!/^127\.0\.0\.1:\d+$/.test(host)) throw Error('Expected loopback deployment')
const rid = randomUUID()
const sql = `
BEGIN;
INSERT INTO run(id,mission_id,config,state,cursor,sim_time_ms)
SELECT '${rid}',mission_id,config,'completed',100000,2499950 FROM run
 WHERE mission_id='riverside-bridge' ORDER BY created_at LIMIT 1;
WITH samples AS (
 SELECT n, ((n-1)/2)*50 AS t, gen_random_uuid()::text AS eid,
 CASE n%2 WHEN 0 THEN 'uav-01' ELSE 'ugv-01' END AS asset,
 (now()-interval '2500 seconds'+((n-1)/2)*interval '50 ms') AS ts
 FROM generate_series(1,100000) n)
INSERT INTO event(run_id,cursor,event_id,source_id,source_epoch,source_sequence,
 sim_time_ms,type,asset_id,backfilled,received_at,body)
 SELECT '${rid}',n,eid,'benchmark','one',n,t,'pose',asset,false,ts,
 jsonb_build_object('schema_version',1,'run_id','${rid}','mission_id','riverside-bridge',
 'source_id','benchmark','source_epoch','one','source_sequence',n,'event_id',eid,
 'sim_time_ms',t,'type','pose','asset_id',asset,'captured_at',ts,
 'payload',jsonb_build_object('position',jsonb_build_array(-122.42+0.002*cos(n/800.0),
 45.55+0.001*sin(n/800.0)+0.0004*(n%2)),'position_source','gnss','measurement_time_ms',t,
 'agl_m',26*(1-n%2),'origin_height_m',26*(1-n%2),'heading_deg',n%360,'speed_mps',5,
 'battery_pct',80,'uncertainty_m',1.5)) FROM samples;
COMMIT;`
execFileSync('docker', [...compose, 'exec', '-T', 'db', 'psql', '-v', 'ON_ERROR_STOP=1', '-U', 'terrain'], {
  input: sql,
})
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' })
try {
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } })
  const origin = 'http://' + host
  const ready = await (await page.request.get(origin + '/api/ready')).json()
  const session = await (
    await page.request.post(origin + '/api/session', { data: { role: 'operator' } })
  ).json()
  if (session.deployment !== 'local') throw Error('Requires local mode')
  await page.goto(origin + '/missions/riverside-bridge?view=replay&run=' + rid)
  const slider = page.getByRole('slider', { name: 'Replay time' })
  await slider.waitFor({ timeout: 240000 })
  if ((await slider.getAttribute('max')) !== '2499950') throw Error('Incomplete recording')
  await page
    .getByText(/Revision 100000/)
    .first()
    .waitFor()
  await page.getByRole('button', { name: 'Split', exact: true }).click()
  await page.locator('.scene-canvas[data-render-ms="0"] canvas').waitFor()
  await page.locator('.leaflet-container[data-render-ms="0"]').waitFor()
  await slider.scrollIntoViewIfNeeded()
  const box = await slider.boundingBox()
  await slider.evaluate((el) => {
    window.samples = []
    el.addEventListener(
      'input',
      () => {
        const start = performance.now(),
          value = el.value
        const painted = () => {
          if (
            ['.leaflet-container', '.scene-canvas'].every(
              (selector) => document.querySelector(selector)?.dataset.renderMs === value,
            )
          ) {
            window.samples.push({ ms: Number(value), elapsed: performance.now() - start })
          } else if (performance.now() - start < 10000) requestAnimationFrame(painted)
        }
        requestAnimationFrame(painted)
      },
      true,
    )
  })
  for (let i = 0; i < 55; i++) {
    await page.mouse.click(box.x + box.width * (0.08 + ((i * 37 + 4) % 83) / 100), box.y + box.height / 2)
    await page.waitForFunction((count) => window.samples.length === count, i + 1, { timeout: 11000 })
  }
  const samples = await page.evaluate(() => window.samples.slice(5))
  const timing = samples.map((s) => s.elapsed).sort((a, b) => a - b)
  const p95 = timing[Math.ceil(0.95 * timing.length) - 1]
  console.log(
    JSON.stringify(
      {
        rid,
        ready,
        revision: execFileSync('git', ['rev-parse', 'HEAD'], { encoding: 'utf8' }).trim(),
        dirty: !!execFileSync('git', ['status', '--porcelain'], { encoding: 'utf8' }).trim(),
        cpu: os.cpus()[0].model,
        logical: os.cpus().length,
        memory: os.totalmem(),
        os: os.release(),
        chrome: browser.version(),
        events: 100000,
        assets: 2,
        hz: 20,
        warmup: 5,
        p95,
        passed: p95 < 1000,
        samples,
      },
      null,
      2,
    ),
  )
  if (p95 >= 1000) process.exitCode = 1
} finally {
  await browser.close()
}
