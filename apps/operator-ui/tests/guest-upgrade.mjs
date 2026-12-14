// Exercise a populated public-mode upgrade on an isolated loopback TLS gateway.
// The private proof file includes the disposable session cookie. Never publish it.
import { chromium, expect } from '@playwright/test'
import { createHash, randomUUID } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import assert from 'node:assert/strict'

const [mode, file] = process.argv.slice(2)
assert(['before', 'restore', 'upgrade'].includes(mode) && file)
const origin = 'https://terrain.localhost:4518'
const prior = mode === 'before' ? null : JSON.parse(await readFile(file, 'utf8'))
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' })
try {
  const page = await browser.newPage({
    baseURL: origin,
    ignoreHTTPSErrors: true,
    storageState: prior?.cookies,
  })
  await page.goto('/api/health')
  const api = (path, data) =>
    page.evaluate(
      async ({ path, data }) => {
        const response = await fetch(
          '/api' + path,
          data
            ? {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(data),
              }
            : {},
        )
        if (!response.ok) throw Error(path + ' returned ' + response.status)
        return response.json()
      },
      { path, data },
    )
  const schema = (await api('/ready')).schema
  assert.equal(schema, mode === 'upgrade' ? '0008' : '0006')
  const session = await api('/session', prior ? undefined : { role: 'operator' })
  assert.equal(session.deployment, 'public')
  if (prior) await api('/session/mode', { mode: 'live' })
  const [mission] = await api('/missions')
  const [run] = await api('/missions/' + mission.id + '/runs')
  const path = '/runs/' + run.id
  const command = async (action, version) => {
    const intent = {
      action,
      mode: 'live',
      expected_version: version,
      session_epoch: 0,
      idempotency_key: randomUUID(),
      expires_at: new Date(Date.now() + 25000).toISOString(),
    }
    const sent = await api(path + '/commands', intent)
    assert.equal(sent.status, 'accepted')
    await expect
      .poll(async () => (await api(path + '/commands')).find((row) => row.id === sent.id).status, {
        timeout: 30000,
      })
      .toBe('applied')
    return intent
  }
  let start
  if (!prior) {
    start = await command('start', 0)
    await expect
      .poll(async () => (await api(path + '/findings'))[0]?.media[0]?.status, { timeout: 30000 })
      .toBe('ready')
    await command('abort', 1)
    await page.waitForTimeout(3000)
  } else {
    start = prior.start
    assert.equal((await api(path + '/commands', start)).status, 'applied')
  }
  const refreshed = await api(path)
  assert.equal(refreshed.state, 'aborted')
  assert.equal(refreshed.control_version, 2)
  const events = []
  while (events.length < refreshed.cursor) {
    const part = await api(path + '/events?after=' + events.length + '&revision=' + refreshed.cursor)
    assert(part.events.length)
    for (const event of part.events) {
      assert.equal(event.cursor, events.length + 1)
      events.push(event)
    }
  }
  assert.equal(
    events.filter((e) => e.type === 'command_lifecycle' && e.payload.status === 'applied').length,
    2,
  )
  const report = await api(path + '/export')
  const images = {}
  for (const finding of report.findings)
    for (const m of finding.media)
      for (const url of [m.url, m.thumbnail_url]) {
        images[url] = await page.evaluate(async (url) => {
          const response = await fetch(url)
          if (!response.ok) throw Error('Media unavailable')
          return Array.from(
            new Uint8Array(await crypto.subtle.digest('SHA-256', await response.arrayBuffer())),
          )
            .map((n) => n.toString(16).padStart(2, '0'))
            .join('')
        }, url)
      }
  assert(Object.keys(images).length >= 2)
  const digest = (data) => createHash('sha256').update(JSON.stringify(data)).digest('hex')
  const proof = {
    workspace: session.workspace,
    mission: mission.id,
    run: run.id,
    config: digest(refreshed.config),
    cursor: events.length,
    events: digest(events),
    images,
    report: digest([
      report.route_version,
      report.route,
      report.state,
      report.findings.map(({ provenance, ...finding }) => {
        assert.equal(
          provenance,
          mode === 'upgrade'
            ? 'Synthetic simulator observation'
            : 'Synthetic Riverside Bridge scenario observation',
        )
        return finding
      }),
      report.outage_intervals,
      report.source_mode,
    ]),
  }
  if (!prior)
    await writeFile(file, JSON.stringify({ start, proof, cookies: await page.context().storageState() }), {
      mode: 0o600,
      flag: 'wx',
    })
  else assert.deepEqual(proof, prior.proof)
  await page.goto('/missions/' + mission.id + '?view=replay&run=' + run.id)
  const slider = page.getByRole('slider', { name: 'Replay time' })
  await expect(slider).toBeVisible({ timeout: 30000 })
  await slider.press('End')
  await expect(page.locator('.finding-list button').first()).toBeVisible()
  console.log({
    mode,
    schema,
    chrome: browser.version(),
    cursor: proof.cursor,
    events: proof.events,
    report: proof.report,
    images: Object.values(images),
    applied: 2,
  })
} finally {
  await browser.close()
}
