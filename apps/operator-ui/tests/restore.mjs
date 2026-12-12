import { execFileSync } from 'node:child_process'
import { chromium, expect } from '@playwright/test'
import { createHash, randomUUID } from 'node:crypto'
import { readFile, writeFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
const [mode, origin, file] = process.argv.slice(2)
// The stopped recording has no pending receipt or outbox. Compare its durable
// checkpoint, excluding the source epoch which must change on process restart.
function edgeCheckpoint(rid) {
  const script = `
import json, sqlite3, sys
db = sqlite3.connect("file:/data/edge.sqlite?mode=ro", uri=True)
rid = (sys.argv[1],)
for table in ("queue","inflight","loss"):
    assert not db.execute("SELECT 1 FROM " + table + " WHERE run_id=?", rid).fetchone()
state, = db.execute("SELECT checkpoint FROM runs WHERE id=?", rid).fetchone()
data = json.loads(state)
assert not data.get("receipt")
assert data["run"]["state"] == "aborted" and data["run"]["control_version"] == 2
print(state)
`
  const container = mode === 'before' ? 'terrain-delivery-edge-1' : 'terrain-restore-ci-edge-1'
  return createHash('sha256')
    .update(execFileSync('docker', ['exec', '-i', container, 'python', '-', rid], { input: script }))
    .digest('hex')
}
assert(['before', 'after'].includes(mode) && /^http:\/\/127\.0\.0\.1:\d+$/.test(origin) && file)
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' })
try {
  const page = await browser.newPage({ baseURL: origin })
  const request = async (path, body) => {
    const response = await page.request.fetch(path, { method: body ? 'POST' : 'GET', data: body })
    await expect(response).toBeOK()
    return response
  }
  const api = async (...args) => (await request(...args)).json()
  assert.equal((await api('/api/session', { role: 'operator' })).deployment, 'local')
  let mid, rid, start
  if (mode === 'before') {
    mid = (await api('/api/missions', { name: 'Cold recovery ' + randomUUID() })).id
    rid = (await api('/api/missions/' + mid + '/runs', { expected_revision: 1 })).id
  } else ({ mid, rid, start } = JSON.parse(await readFile(file, 'utf8')))
  const path = '/api/runs/' + rid
  const command = async (action, version) => {
    const intent = {
      action,
      actor: 'operator',
      mode: 'live',
      expected_version: version,
      idempotency_key: randomUUID(),
      expires_at: new Date(Date.now() + 25000).toISOString(),
    }
    const result = await api(path + '/commands', intent)
    assert.equal(result.status, 'accepted')
    await expect
      .poll(async () => (await api(path + '/commands')).find((c) => c.id === result.id).status, {
        timeout: 30000,
      })
      .toBe('applied')
    return intent
  }
  if (mode === 'before') {
    start = await command('start', 0)
    await expect
      .poll(async () => (await api(path + '/findings'))[0]?.media[0]?.status, { timeout: 30000 })
      .toBe('ready')
    // Resolve the observation before the snapshot. Otherwise a legitimate
    // expiration while the service is offline changes the recording on restart.
    const [item] = await api(path + '/decisions')
    assert.equal(item.state, 'open')
    const deferred = await api(path + '/decisions/' + item.finding_id, {
      choice: 'defer',
      version: item.version,
      actor: 'operator',
      rationale: 'Inspect the obstruction after the recovery exercise',
      expected_version: 1,
      session_epoch: 0,
      expires_at: new Date(Date.now() + 25000).toISOString(),
      idempotency_key: randomUUID(),
    })
    assert.equal(deferred.state, 'deferred')
    await command('abort', 1)
    await expect
      .poll(
        async () =>
          (await api(path + '/findings')).every(
            (finding) => finding.media.length && finding.media.every((media) => media.status === 'ready'),
          ),
        { timeout: 30000 },
      )
      .toBe(true)
    await page.waitForTimeout(3000)
  } else assert.equal((await api(path + '/commands', start)).status, 'applied')
  const run = await api(path)
  assert.equal(run.state, 'aborted')
  assert.equal(run.control_version, 2)
  const events = []
  while (events.length < run.cursor) {
    const part = await api(path + '/events?revision=' + run.cursor + '&after=' + events.length)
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
  const sha = (data) => createHash('sha256').update(data).digest('hex')
  const summary = await api(path + '/export')
  assert.equal(summary.revision, events.length)
  const images = {}
  for (const f of summary.findings)
    for (const m of f.media) {
      for (const url of [m.url, m.thumbnail_url]) images[url] = sha(await (await request(url)).body())
    }
  assert(Object.keys(images).length >= 2)
  const proof = {
    mid,
    rid,
    start,
    ...(process.env.DRILL_HOST === 'github-hosted' && { checkpoint: edgeCheckpoint(rid) }),
    cursor: events.length,
    events: sha(JSON.stringify(events)),
    summary: sha(JSON.stringify(summary)),
    images,
  }
  if (mode === 'before') await writeFile(file, JSON.stringify(proof), { flag: 'wx', mode: 0o600 })
  else {
    assert.deepEqual(proof, JSON.parse(await readFile(file, 'utf8')))
    await page.goto('/missions/' + mid + '?view=replay&run=' + rid)
    const slider = page.getByRole('slider', { name: 'Replay time' })
    await expect(page.locator('.playback')).toContainText('Revision ' + events.length + ' ·', {
      timeout: 30000,
    })
    await page.getByRole('button', { name: 'Split', exact: true }).click()
    await page.getByRole('button', { name: 'Play recording' }).click()
    await expect.poll(async () => Number(await slider.inputValue())).toBeGreaterThan(0)
    await page.getByRole('button', { name: 'Pause playback' }).click()
    await slider.press('Home')
    await page.getByRole('button', { name: 'Next finding' }).click()
    await expect(page.locator('.finding-list button').first()).toBeVisible()
    await slider.press('End')
    for (const view of ['.leaflet-container', '.scene-canvas'])
      await expect(page.locator(view)).toHaveAttribute('data-render-ms', await slider.getAttribute('max'))
  }
  console.log({
    mode,
    cursor: proof.cursor,
    checkpoint: proof.checkpoint,
    events: proof.events,
    summary: proof.summary,
    images,
    applied: 2,
  })
} finally {
  await browser.close()
}
