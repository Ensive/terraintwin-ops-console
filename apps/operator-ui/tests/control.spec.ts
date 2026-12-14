import { expect, test, type Page } from '@playwright/test'
import path from 'node:path'

test.beforeEach(({ baseURL }) => {
  if (new URL(baseURL!).hostname !== '127.0.0.1') throw Error('Run against the isolated local stack')
})

async function createRun(page: Page) {
  const login = await page.request.post('/api/session', { data: { role: 'operator' } })
  await expect(login).toBeOK()
  const actor = (await login.json()).actor
  const mission = await page.request.post('/api/missions', { data: { name: 'Command regression' } })
  await expect(mission).toBeOK()
  const mid = (await mission.json()).id
  const created = await page.request.post('/api/missions/' + mid + '/runs', { data: {} })
  await expect(created).toBeOK()
  const run = await created.json()
  await page.goto('/missions/' + mid + '?run=' + run.id)
  await expect(page.getByRole('button', { name: 'Start simulation', exact: true })).toBeEnabled({
    timeout: 15000,
  })
  return { actor, run, mid, base: '/api/runs/' + run.id }
}
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true })
async function abort(page: Page) {
  await button(page, 'Abort').click()
  await button(page, 'Confirm abort').click()
  await expect(button(page, 'New run')).toBeVisible({ timeout: 15000 })
}
test('offline click never posts after reconnect and explicit retry preserves the original submitted intent', async ({
  page,
  context,
}) => {
  const { actor, base, run } = await createRun(page)
  const posts: Record<string, string>[] = []
  let conceal = false
  await page.route('**' + base + '/commands', async (route) => {
    if (route.request().method() !== 'POST') {
      if (conceal) await route.abort('failed')
      else await route.continue()
      return
    }
    const body = route.request().postDataJSON()
    posts.push(body)
    if (posts.length === 1) {
      conceal = true
      const response = await route.fetch()
      await expect(response).toBeOK()
      expect((await response.json()).status).toBe('accepted')
      await route.abort('failed')
    } else {
      conceal = false
      await route.continue()
    }
  })
  const start = button(page, 'Start simulation')
  await context.setOffline(true)
  await start.click()
  await expect(page.getByText(/Nothing sent/)).toBeVisible()
  await context.setOffline(false)
  // Reproduce the review's nine-second reconnect window, past the 8 s command TTL.
  await page.waitForTimeout(9040)
  expect(posts).toHaveLength(0)
  expect(await (await page.request.get(base + '/commands')).json()).toEqual([])
  // Delay only the run snapshot to reproduce command history overtaking it.
  let resume!: () => void
  const pause = new Promise<void>((resolve) => {
    resume = resolve
  })
  await page.route('**' + base, async (route) => {
    await pause
    await route.continue()
  })
  const before = Date.now()
  await start.click()
  await button(page, 'Retry original request').click()
  await expect(page.locator('.control-record summary')).toContainText('start · applied', { timeout: 15000 })
  await expect(page.getByText('Updating controls after simulator confirmation…')).toBeVisible()
  await expect(button(page, 'Abort')).toBeDisabled()
  resume()
  await expect(button(page, 'Hold simulation')).toBeEnabled({ timeout: 15000 })
  expect(posts).toHaveLength(2)
  expect(posts[0]).toMatchObject({ actor, expected_version: run.control_version, action: 'start' })
  expect(posts[0].idempotency_key).toBeTruthy()
  expect(Date.parse(posts[0].expires_at)).toBeGreaterThanOrEqual(before + 8000)
  expect(posts[1]).toEqual(posts[0])
  expect(await (await page.request.get(base + '/commands')).json()).toHaveLength(1)
  expect((await (await page.request.get(base)).json()).control_version).toBe(run.control_version + 1)
  await abort(page)
})

test('lost upload response reuses one attachment and replay link seeks the pinned observation in both views', async ({
  page,
}) => {
  const { base, mid, run } = await createRun(page)
  await button(page, 'Start simulation').click()
  await expect(page.locator('.finding-list button').first()).toBeVisible({ timeout: 30000 })
  await page.locator('.finding-list button').first().click()
  const dialog = page.getByRole('dialog')
  const finding = (await (await page.request.get(base + '/findings')).json())[0]
  const ids: string[] = []
  // Keep the native multipart request intact. Discard only the application's
  // first response, after the API has acknowledged the committed attachment.
  const endpoint = '/api/findings/' + finding.id + '/media'
  page.on('response', async (response) => {
    if (
      response.url().endsWith(endpoint) &&
      response.request().method() === 'POST' &&
      response.status() === 202
    )
      ids.push((await response.json()).id)
  })
  await page.evaluate((endpoint) => {
    const original = window.fetch
    window.fetch = async (...args) => {
      const result = await original(...args)
      if (result.url.endsWith(endpoint) && result.status === 202) {
        window.fetch = original
        await result.arrayBuffer()
        throw new TypeError('Lost upload acknowledgement')
      }
      return result
    }
  }, endpoint)
  const upload = dialog.locator('input[type=file]')
  await upload.setInputFiles(path.resolve('public/site/sensor.jpg'))
  await expect(dialog.getByRole('alert')).toBeVisible()
  await upload.setInputFiles(path.resolve('public/site/sensor.jpg'))
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await expect.poll(() => ids.length).toBe(2)
  expect(ids[0]).toBe(ids[1])
  await expect(dialog.locator('img')).toHaveCount(2, { timeout: 15000 })
  await expect
    .poll(() =>
      dialog
        .locator('img')
        .evaluateAll((nodes) => nodes.every((node) => (node as HTMLImageElement).naturalWidth > 0)),
    )
    .toBe(true)
  expect((await (await page.request.get(base + '/findings')).json())[0].media).toHaveLength(2)
  await page.keyboard.press('Escape')
  await abort(page)
  const url = '/missions/' + mid + '/findings/' + finding.id + '?view=replay&run=' + run.id
  await page.goto(url)
  const slider = page.getByRole('slider', { name: 'Replay time', includeHidden: true })
  const time = String(finding.sim_time_ms)
  await expect(dialog).toContainText(finding.title)
  await expect(slider).toHaveValue(time)
  await expect(page.locator('.leaflet-container')).toHaveAttribute('data-render-ms', time)
  await expect(dialog.locator('img')).toHaveCount(2)
  await expect(button(page, 'Mark reviewed')).toBeDisabled()
  await page.keyboard.press('Escape')
  await button(page, 'Split').click()
  await expect(page.locator('.scene-canvas')).toHaveAttribute('data-render-ms', time)
  await slider.press('End')
  await expect(slider).not.toHaveValue(time)
  await page.locator('.finding-list button').first().click()
  await expect(dialog).toContainText(finding.title)
  await expect(slider).toHaveValue(time)
  for (const selector of ['.leaflet-container', '.scene-canvas'])
    await expect(page.locator(selector)).toHaveAttribute('data-render-ms', time)
  await expect(page.locator('.finding-list button[aria-pressed=true]')).toContainText(finding.title)
})

test('390 px keyboard plan revisions preserve live settings and disable viewer controls', async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const { base, mid, run } = await createRun(page)
  await button(page, 'Start simulation').press('Enter')
  await expect(button(page, 'Hold simulation')).toBeEnabled({ timeout: 15000 })
  await button(page, 'Hold simulation').press('Enter')
  await expect(button(page, 'Resume')).toBeEnabled({ timeout: 15000 })
  await button(page, 'Edit plan').press('Enter')
  const east = page.getByRole('spinbutton', { name: 'Waypoint 1 east', exact: true })
  const original = Number(await east.inputValue())
  await east.fill(String(original + 20000))
  const save = button(page, 'Validate & save revision')
  await save.press('Enter')
  await expect(page.getByText(/Keep each distinct waypoint/)).toBeVisible()
  const launch = button(page, 'Create run from plan')
  await expect(launch).toBeDisabled()
  await east.fill(String(original + 2))
  await page.getByLabel('Simulation scenario').selectOption('gnss_degradation')
  await save.press('Enter')
  await expect(page.getByText(/Saved plan revision 2/)).toBeVisible()
  await expect(page.getByText(/Route crosses synthetic low-link/)).toBeVisible()
  await expect(page.locator('.run-comparison')).toContainText('Frozen v1')
  await expect(page.locator('.run-comparison')).toContainText('Saved v2')
  await expect(page.locator('.control-record summary')).toContainText('hold · applied')
  expect((await (await page.request.get(base)).json()).config).toEqual(run.config)
  await expect(launch).toBeEnabled()
  await launch.press('Enter')
  await expect(button(page, 'Start simulation')).toBeEnabled({ timeout: 15000 })
  const latest = (await (await page.request.get('/api/missions/' + mid + '/runs')).json())[0]
  expect(latest.config).toMatchObject({ revision: 2, scenario: 'gnss_degradation' })
  expect(latest.config.route).not.toEqual(run.config.route)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  await abort(page)
  await page.goto('/missions/' + mid + '?run=' + run.id)
  await expect(button(page, 'Resume')).toBeEnabled()
  await button(page, 'Resume').press('Enter')
  await expect(button(page, 'Hold simulation')).toBeEnabled({ timeout: 15000 })
  await button(page, 'Open navigation').press('Enter')
  await page.getByRole('button', { name: /Local operator/ }).press('Enter')
  await button(page, 'Switch to viewer').press('Enter')
  await expect(page.getByText(/Viewer session/)).toBeVisible()
  await expect(button(page, 'Hold simulation')).toBeDisabled()
  await expect(button(page, 'Abort')).toBeDisabled()
  await button(page, 'Edit plan').press('Enter')
  await expect(save).toBeDisabled()
  await expect(launch).toBeDisabled()
  await page.request.post('/api/session', { data: { role: 'operator' } })
  await page.goto('/missions/' + mid + '?run=' + run.id)
  await abort(page)
})

test('101st run bookmark resolves directly and remains selectable after refresh', async ({ page }) => {
  test.setTimeout(180000)
  await page.request.post('/api/session', { data: { role: 'operator' } })
  const mid = (
    await (await page.request.post('/api/missions', { data: { name: 'Pagination rehearsal' } })).json()
  ).id
  let first = ''
  for (let n = 0; n < 101; n++) {
    const started = await page.request.post('/api/missions/' + mid + '/runs', {
      data: { source_mode: 'ros2' },
    })
    await expect(started).toBeOK()
    const { id } = await started.json()
    if (!first) first = id
    await expect(await page.request.post('/api/runs/' + id + '/finish-capture', { data: {} })).toBeOK()
  }
  const recent = await (await page.request.get('/api/missions/' + mid + '/runs')).json()
  expect(recent).toHaveLength(100)
  expect(recent.map((r: { id: string }) => r.id)).not.toContain(first)
  await page.goto('/missions/' + mid + '?view=replay&run=' + first)
  const selector = page.getByLabel('Recorded run')
  await expect(selector).toHaveValue(first)
  await page.reload()
  await expect(selector).toHaveValue(first)
  await expect(page.getByRole('slider', { name: 'Replay time' })).toBeVisible()
})

test('search, site and status filters, duplicate and concurrent revision conflict', async ({ page }) => {
  await page.request.post('/api/session', { data: { role: 'operator' } })
  const name = 'Library test ' + crypto.randomUUID()
  await page.goto('/?view=library')
  await page.getByLabel('Mission name').fill(name)
  await button(page, 'Create mission').click()
  await expect(page.getByRole('heading', { name, exact: true })).toBeVisible()
  await button(page, 'New run').click()
  await expect(button(page, 'Start simulation')).toBeEnabled({ timeout: 15000 })
  await abort(page)
  await button(page, 'Mission library').click()
  await page.getByLabel('Search missions').fill(name)
  await page.getByLabel('Site filter').selectOption({ label: 'Riverside Bridge' })
  await page.getByLabel('Latest run status').selectOption('running')
  await expect(page.getByText('No matching missions.')).toBeVisible()
  await page.getByLabel('Latest run status').selectOption('aborted')
  await expect(page.locator('.mission-link')).toHaveCount(1)
  await button(page, 'Run history for ' + name).click()
  await expect(page.locator('.run-link')).toContainText('aborted')
  await button(page, 'Duplicate ' + name).click()
  await expect(page.getByRole('heading', { name: name + ' copy', exact: true })).toBeVisible()
  await button(page, 'Edit plan').click()
  await page.getByRole('spinbutton', { name: 'Waypoint 1 east', exact: true }).press('ArrowUp')
  const mid = new URL(page.url()).pathname.split('/').pop()
  const current = await (await page.request.get('/api/missions/' + mid)).json()
  await expect(
    await page.request.put('/api/missions/' + mid + '/plan', {
      data: {
        expected_revision: current.revision,
        route: current.route,
        scenario: 'recovery',
      },
    }),
  ).toBeOK()
  await expect(button(page, 'Load saved revision')).toBeVisible({ timeout: 10000 })
  await expect(button(page, 'Create run from plan')).toBeDisabled()
  await expect(button(page, 'Validate & save revision')).toBeDisabled()
  await button(page, 'Load saved revision').click()
  await expect(page.getByLabel('Simulation scenario')).toHaveValue('recovery')
  await expect(button(page, 'Create run from plan')).toBeEnabled()
})
