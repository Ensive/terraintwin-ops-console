// Run only against the named disposable local Compose project. This suspends
// the simulator for all of that project's runs during the second drill.
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { chromium, expect } from '@playwright/test'
import assert from 'node:assert/strict'

const root = fileURLToPath(new URL('../../../', import.meta.url))
const project = process.env.DRILL_PROJECT
if (!['terrain-delivery', 'terraintwin-verify'].includes(project))
  throw Error('Use an isolated terrain-delivery or terraintwin-verify project')
function compose(...args) {
  return execFileSync('docker', ['compose', '-p', project, '-f', root + 'compose.yaml', ...args], {
    encoding: 'utf8',
  }).trim()
}
const endpoint = compose('port', 'web', '80')
if (!/^127\.0\.0\.1:[0-9]+$/.test(endpoint)) throw Error('Local project web port required')
const baseURL = process.env.DRILL_VITE === '1' ? 'http://127.0.0.1:4173' : 'http://' + endpoint
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' })
try {
  const page = await browser.newPage({ baseURL, viewport: { width: 1440, height: 960 } })
  page.setDefaultTimeout(15000)
  const check = expect.configure({ timeout: 15000 })
  const evidence = {
    date: new Date().toISOString(),
    revision: execFileSync('git', ['rev-parse', 'HEAD'], { cwd: root, encoding: 'utf8' }).trim(),
    dirty: !!execFileSync('git', ['status', '--porcelain'], { cwd: root, encoding: 'utf8' }).trim(),
    chrome: browser.version(),
  }
  async function api(path, data) {
    const res = data
      ? await page.request.post('/api/' + path, { data })
      : await page.request.get('/api/' + path)
    await check(res).toBeOK()
    return res.json()
  }
  const session = await api('session', { role: 'operator' })
  assert.equal(session.deployment, 'local')
  evidence.schema = (await api('ready')).schema
  assert.equal(evidence.schema, '0008')
  const button = (name) => page.getByRole('button', { name, exact: true })
  const reading = (name) => page.getByText(name, { exact: true }).locator('..').locator('dd')
  const stream = page.locator('.stream-status')
  const overview = async () => await button('Mission overview').click()
  const diagnostics = async () => await button('Diagnostics').click()
  async function begin(scenario) {
    const mission = await api('missions', { name: 'Contact and evidence drill · ' + scenario, scenario })
    const run = await api('missions/' + mission.id + '/runs', {})
    await page.goto('/missions/' + mission.id + '?run=' + run.id)
    await button('Start simulation').click()
    await check(button('Hold simulation')).toBeEnabled()
    return run
  }
  async function abort() {
    await button('Abort').click()
    await button('Confirm abort').click()
    await check(button('New run')).toBeVisible()
  }
  const first = await begin('nominal')
  evidence.run = first.id
  evidence.pack = first.config.terrain_version
  const diag = () => api('runs/' + first.id + '/diagnostics')
  const linked = () => check(reading('Device link')).toHaveText('Available')
  await button('Split').click()
  await check(page.locator('.scene-canvas canvas')).toBeVisible()
  await diagnostics()
  await linked()
  await button('Degrade GNSS').click()
  await check(reading('UAV-01')).toContainText('last known')
  await linked()
  await check(stream).toHaveText('Stream connected')
  evidence.gnss = {
    pose: await reading('UAV-01').innerText(),
    link: await reading('Device link').innerText(),
  }
  await overview()
  for (const view of ['.terrain-map', '.terrain-scene']) {
    const label = page.locator(view + ' .last-positions')
    await check(label).toContainText('UAV-01')
    await check(label).toContainText('UGV-01')
  }
  await button('Return home').click()
  await check(page.locator('.control-record summary')).toContainText('Return home requires recent GNSS')
  await check(page.locator('.feed-row.command_lifecycle').first()).toContainText(
    'Return home requires recent GNSS',
  )
  await diagnostics()
  await button('Restore GNSS').click()
  await check(reading('UAV-01')).toContainText('gnss')
  try {
    compose('stop', '-t', '5', 'edge')
    const frozen = await diag()
    await check(reading('Device link')).toHaveText('Stale')
    await check(stream).toHaveText('Stream connected')
    const still = await diag()
    assert.equal(still.edge_reported_at, frozen.edge_reported_at)
    assert.equal(still.edge_buffered, frozen.edge_buffered)
    evidence.edgeStopped = {
      link: await reading('Device link').innerText(),
      queue: await reading('Queue · last known').innerText(),
      stream: await stream.innerText(),
      apiReady: (await api('ready')).ok,
    }
    await overview()
    await check(button('Hold simulation')).toBeDisabled()
    await check(page.getByText(/Command channel unavailable/)).toBeVisible()
  } finally {
    compose('start', 'edge')
  }
  console.error('Edge restarted safely')
  await diagnostics()
  await linked()
  await button('Disconnect browser').click()
  await check(stream).toHaveText('Stream disconnected')
  const old = await reading('Last device contact').innerText()
  await check(reading('Last device contact')).not.toHaveText(old)
  await linked()
  evidence.browserPaused = {
    stream: await stream.innerText(),
    link: await reading('Device link').innerText(),
    pose: await reading('UAV-01').innerText(),
  }
  await button('Reconnect').click()
  await check(stream).toHaveText('Stream connected')
  await button('Interrupt asset link').click()
  await check(reading('Device link')).toHaveText('Stale')
  await check(stream).toHaveText('Stream connected')
  const interrupted = await diag()
  await button('Restore asset link').click()
  await linked()
  await check.poll(async () => (await diag()).duplicates).toBeGreaterThan(interrupted.duplicates)
  await check(reading('UAV-01')).toContainText('gnss')
  await check(stream).toHaveText('Stream connected')
  const recovered = await diag()
  assert.equal(recovered.permanent_loss, 0)
  async function backfillCount(rid) {
    const high = (await api('runs/' + rid + '/snapshot')).revision
    let count = 0,
      after = interrupted.committed
    while (after < high) {
      const batch = await api('runs/' + rid + '/events?after=' + after + '&limit=500&revision=' + high)
      assert.ok(batch.cursor > after)
      count += batch.events.filter((e) => e.backfilled).length
      after = batch.cursor
    }
    return count
  }
  evidence.recovery = {
    link: await reading('Device link').innerText(),
    duplicates: recovered.duplicates,
    permanent_loss: recovered.permanent_loss,
    backfilled: await backfillCount(first.id),
  }
  assert.ok(evidence.recovery.backfilled > 0)
  await overview()
  await abort()
  const second = await begin('overflow')
  await diagnostics()
  await check(reading('Outage switch · simulator only')).toHaveText('On', { timeout: 30000 })
  await check(stream).toHaveText('Stream connected')
  await check
    .poll(async () => (await api('runs/' + second.id + '/diagnostics')).permanent_loss, { timeout: 30000 })
    .toBeGreaterThan(0)
  await linked()
  await check(stream).toHaveText('Stream connected')
  await check(reading('Permanent loss')).not.toHaveText('0')
  evidence.overflow = {
    run: second.id,
    loss: await reading('Permanent loss').innerText(),
    link: await reading('Device link').innerText(),
    stream: await stream.innerText(),
  }
  await overview()
  await abort()
  await button('Mission replay').click()
  const gap = page.locator('.loss-list button').first()
  await check(gap).toBeVisible()
  await gap.click()
  await check(page.locator('.gap-warning')).toContainText('Missing evidence')
  await check(page.locator('.feed-row.gap').first()).toContainText('records lost')
  await check(page.locator('.scrubber i').first()).toBeVisible()
  evidence.overflow.gap = await gap.innerText()
  evidence.overflow.atGap = await page.locator('.gap-warning').innerText()
  await page.setViewportSize({ width: 390, height: 844 })
  await check(page.locator('.gap-warning')).toBeVisible()
  await check(page.locator('.measurement')).toContainText('evidence missing')
  assert.ok((await page.evaluate(() => document.documentElement.scrollWidth)) <= 390)
  console.log(JSON.stringify(evidence, null, 2))
} finally {
  await browser.close()
}
