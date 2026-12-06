import { chromium, expect as baseExpect } from '@playwright/test'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import path from 'node:path'
const expect = baseExpect.configure({ timeout: 18000 })
const base = process.env.DEMO_URL || 'http://127.0.0.1:4180'
const out = path.resolve(process.env.DEMO_ARTIFACTS || '../../docs/evidence')
await mkdir(out, { recursive: true })
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome', headless: true })
const context = await browser.newContext({
  baseURL: base,
  viewport: { width: 1440, height: 960 },
  recordVideo: { dir: path.join(out, '.capture'), size: { width: 1440, height: 960 } },
  reducedMotion: 'reduce',
})
context.setDefaultTimeout(15000)
const login = await context.request.post('/api/session', { data: { role: 'operator' } })
const response = await context.request.post('/api/missions', {
  data: { name: 'Riverside Bridge · Field inspection' },
})
if (!response.ok())
  throw Error('Could not create walkthrough mission ' + response.status() + ' ' + (await response.text()))
const mission = await response.json()
const page = await context.newPage()
const video = page.video(),
  start = Date.now(),
  faults = [],
  cues = []
page.on('pageerror', (err) => faults.push(err.message))
function button(name) {
  return page.getByRole('button', { name, exact: true })
}
async function at(s, text) {
  await page.waitForTimeout(Math.max(0, start + s * 1000 - Date.now()))
  const elapsed = (Date.now() - start) / 1000
  cues.push({ seconds: elapsed, text })
  console.log(elapsed.toFixed(1), text)
}
function stamp(s) {
  return new Date(Math.round(s * 1000)).toISOString().slice(11, 23)
}
let done = false
try {
  await page.goto('/missions/' + mission.id)
  await page.getByRole('heading', { name: 'Terrain overview' }).waitFor()
  await at(
    2,
    'Riverside Bridge is a fictional local survey. Inspect storm damage to the bridge and access roads.',
  )
  await button('Layers').click()
  await page.getByLabel('Planned inspection points').check()
  await at(14, 'The geofence bounds the route. Fixed polygons illustrate low-link areas.')
  await button('Layers').click()
  await button('Fit site to map').click()
  await at(25, 'Edit an inspection waypoint in the local east/north frame.')
  await button('Edit plan').click()
  const east = page.getByRole('spinbutton', { name: 'Waypoint 1 east', exact: true })
  await east.fill(String(Number(await east.inputValue()) + 2))
  await at(
    36,
    'Save a revision. PostGIS validates the route and reports the crossing of a synthetic low-link zone.',
  )
  await button('Validate & save revision').click()
  await expect(page.getByText('Plan v2', { exact: true })).toBeVisible()
  await at(52, 'Create a run with a frozen copy of plan revision 2.')
  await button('Create run from plan').click()
  await button('Start simulation').waitFor()
  await at(
    60,
    'Start the simulator. The HTTP command is recorded before the edge process applies the transition.',
  )
  await button('Start simulation').click()
  const hold = button('Hold simulation')
  const expired = page.getByText('Command expired', { exact: true })
  await expect(hold.or(expired)).toBeVisible()
  if (await expired.isVisible()) await button('Start simulation').click()
  await expect(hold).toBeVisible()
  const runs = await (await context.request.get('/api/missions/' + mission.id + '/runs')).json()
  const rid = runs[0].id
  await at(74, 'Compare the same reported positions in the local raster and 3D terrain.')
  await button('Split').click()
  await page.locator('.terrain-scene canvas').waitFor()
  await at(85, 'Select the ground vehicle, then return to the aerial inspection asset.')
  await page.locator('.asset-card').nth(1).click()
  await page.waitForTimeout(3000)
  await page.locator('.asset-card').nth(0).click()
  await at(99, 'GNSS and asset-link quality can change independently.')
  await button('Diagnostics').click()
  await button('Degrade GNSS').click()
  await expect(button('Restore GNSS')).toBeVisible()
  await button('Mission overview').click()
  await at(
    108,
    'The last known position stays on the map while the synthetic uncertainty radius and measurement age grow.',
  )
  await page.locator('.pose-detail summary').click()
  await at(
    119,
    'Open a recorded finding and its processed image. These observations and media fixtures are synthetic.',
  )
  await page.locator('.finding-list button').first().click()
  const detail = page.getByRole('dialog')
  await detail.getByRole('img').first().waitFor()
  await at(132, 'Review the evidence, then restore GNSS.')
  await button('Mark reviewed').click()
  await expect(button('Reopen')).toBeVisible()
  await button('Close finding').click()
  await button('Diagnostics').click()
  await button('Restore GNSS').click()
  await expect(button('Degrade GNSS')).toBeVisible()
  await at(150, 'Interrupt the complete asset link. The browser remains connected to the API.')
  await button('Interrupt asset link').click()
  await expect(button('Restore asset link')).toBeVisible()
  await button('Mission overview').click()
  await at(158, 'The reported pose is stale. A hold command cannot be applied over the interrupted link.')
  await button('Hold simulation').click()
  await expect(page.getByText('Command rejected', { exact: true })).toBeVisible()
  await at(
    168,
    'Restore the link. The edge uploads its durable backlog, and duplicate records are reconciled.',
  )
  await button('Diagnostics').click()
  await button('Restore asset link').click()
  await expect(button('Interrupt asset link')).toBeVisible()
  await at(
    184,
    'Finish this inspection run with an explicit abort. Its accepted records remain available for replay.',
  )
  await button('Mission overview').click()
  await button('Abort').click()
  await button('Confirm abort').click()
  await expect(button('New run')).toBeVisible()
  await at(
    195,
    'Open the recorded mission. The replay clock drives both spatial views and the telemetry inspector.',
  )
  await button('Mission replay').click()
  await page.getByRole('slider', { name: 'Replay time' }).waitFor({ timeout: 40000 })
  await button('Next finding').click()
  await at(210, 'Step to a finding, then play the indexed recording at four times speed.')
  await page.getByRole('combobox', { name: 'Playback speed' }).selectOption('4')
  await button('Play recording').click()
  await at(
    220,
    'Pause and seek backward. The worker reconstructs state in event-time order after received backfill.',
  )
  if (await button('Pause playback').count()) await button('Pause playback').click()
  const slider = page.getByRole('slider', { name: 'Replay time' })
  await slider.fill(String(Math.round((Number(await slider.getAttribute('max')) * 0.33) / 50) * 50))
  await at(234, 'Select the next observation to see its linked location and image.')
  if (await button('Next finding').isEnabled()) await button('Next finding').click()
  await page.locator('.finding-list button').first().click()
  await page.waitForTimeout(5000)
  await button('Close finding').click()
  await at(250, 'Return to live through a current snapshot and resume the stream from its cursor.')
  await button('Return to live').click()
  await expect(page.getByText('Stream connected', { exact: true })).toBeVisible()
  await at(
    260,
    'Inspect canonical ingestion counts, permanent loss, duplicate reconciliation and client coalescing.',
  )
  await button('Diagnostics').click()
  const diag = await (await context.request.get('/api/runs/' + rid + '/diagnostics')).json()
  await at(
    270,
    'The diagnostics API measured HTTP p95 at ' +
      diag.http_p95_ms +
      ' ms across its most recent ' +
      diag.http_sample_count +
      ' requests.',
  )
  await at(280, 'Return to the mission and open the persisted human-readable inspection export.')
  await button('Mission overview').click()
  await page.getByRole('link', { name: 'Summary', exact: true }).scrollIntoViewIfNeeded()
  const summaryHref = await page.getByRole('link', { name: 'Summary', exact: true }).getAttribute('href')
  await page.goto(summaryHref)
  await at(
    289,
    'PostGIS stores the plan, run and canonical events. The edge persists its outbox in SQLite. The S3 store serves the synthetic evidence images.',
  )
  await at(298, 'End of field inspection.')
  await page.waitForTimeout(Math.max(0, start + 300000 - Date.now()))
  if (faults.length) throw Error(faults.join('\n'))
  const text = await (await context.request.get('/api/runs/' + rid + '/export?format=text')).text()
  if (!text.includes('revision 2') || !text.includes('aborted'))
    throw Error('Expected plan revision 2 and aborted run')
  await writeFile(
    path.join(out, 'walkthrough.vtt'),
    'WEBVTT\n\n' +
      cues
        .map((c, i) => stamp(c.seconds) + ' --> ' + stamp(cues[i + 1]?.seconds ?? 300) + '\n' + c.text)
        .join('\n\n') +
      '\n',
  )
  await writeFile(
    path.join(out, 'walkthrough.json'),
    JSON.stringify(
      {
        mission: mission.id,
        run: rid,
        browser: browser.version(),
        viewport: [1440, 960],
        recording: 'headless Chrome, actual local stack, silent video with companion WebVTT captions',
        durationSeconds: (Date.now() - start) / 1000,
        pageErrors: faults,
        diagnostics: {
          http_p95_ms: diag.http_p95_ms,
          http_sample_count: diag.http_sample_count,
          committed: diag.committed,
          duplicates: diag.duplicates,
          permanent_loss: diag.permanent_loss,
        },
        captions: cues,
        export: text,
      },
      null,
      2,
    ),
  )
  done = true
} finally {
  await context.close()
  if (done) await video.saveAs(path.join(out, 'walkthrough.webm'))
  await video.delete()
  await browser.close()
}
