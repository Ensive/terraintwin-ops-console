import { test, expect } from '@playwright/test'
import path from 'node:path'
test('saved route to reviewed media, recorded replay and persisted export', async ({ page, baseURL }) => {
  const origin = new URL(baseURL!).origin
  const rehearsal = new URL(origin).hostname === 'terrain.localhost' && origin.startsWith('https://')
  if (rehearsal) await page.goto('/api/health')
  async function api<T>(path: string, body?: Record<string, unknown>): Promise<T> {
    const method = body === undefined ? 'GET' : 'POST'
    if (rehearsal) {
      // Chromium resolves *.localhost to loopback even on hosts where Node's getaddrinfo does not.
      // Same-origin browser POSTs include the actual Origin and share this page's Secure cookie.
      return page.evaluate(
        async ({ path, method, body }) => {
          const response = await fetch(path, {
            method,
            credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: body === undefined ? undefined : JSON.stringify(body),
          })
          if (!response.ok) throw new Error(method + ' ' + path + ' returned ' + response.status)
          return response.json()
        },
        { path, method, body },
      )
    }
    const response = await page.request.fetch(path, { method, data: body, headers: { Origin: origin } })
    await expect(response).toBeOK()
    return response.json()
  }
  const identity = await api<{ workspace: string; deployment?: string }>('/api/session', { role: 'operator' })
  const mission = await api<{ id: string }>('/api/missions', { name: 'Riverside acceptance survey' })
  const faults: string[] = []
  page.on('pageerror', (e) => faults.push(e.message))
  await page.goto('/missions/' + mission.id)
  if (identity.deployment === 'public') {
    await expect(page.getByText('Your private workspace', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /Switch to/ })).toHaveCount(0)
    expect(await api('/api/session')).toMatchObject({ workspace: identity.workspace, role: 'operator' })
  }
  await page.getByRole('button', { name: 'Edit plan', exact: true }).click()
  const east = page.getByRole('spinbutton', {
    name: 'Waypoint 1 east',
    exact: true,
  })
  await east.fill(String(Number(await east.inputValue()) + 1))
  const saved = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().endsWith('/plan'))
  await page.getByRole('button', { name: 'Validate & save revision' }).click()
  expect((await (await saved).json()).revision).toBe(2)
  await page.getByRole('button', { name: 'Create run from plan' }).click()
  await page.getByRole('button', { name: 'Start simulation', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Hold simulation', exact: true })).toBeVisible()
  const rid = (await api<{ id: string }[]>('/api/missions/' + mission.id + '/runs'))[0].id
  await expect
    .poll(
      async () =>
        Object.keys((await api<{ assets: object }>('/api/runs/' + rid + '/snapshot')).assets).length,
    )
    .toBe(2)
  await expect(page.getByText('Stream connected', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Split', exact: true }).click()
  await expect(page.locator('.terrain-scene canvas')).toBeVisible()
  await expect(page.locator('.finding-list button').first()).toBeVisible({
    timeout: 30000,
  })
  await page.locator('.finding-list button').first().click()
  await expect(page.getByRole('dialog')).toBeVisible()
  const images = page.getByRole('dialog').getByRole('img', { name: /Inspection attachment for/ })
  await expect(images.first()).toBeVisible()
  await expect
    .poll(() => images.first().evaluate((el) => (el as HTMLImageElement).naturalWidth))
    .toBeGreaterThan(0)
  await page.locator('input[type=file]').setInputFiles(path.resolve('public/site/sensor.jpg'))
  await expect(images).toHaveCount(2, {
    timeout: 15000,
  })
  await page.getByRole('button', { name: 'Mark reviewed', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Reopen', exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Close finding', exact: true }).click()
  await page.getByRole('button', { name: 'Abort', exact: true }).click()
  await page.getByRole('button', { name: 'Confirm abort', exact: true }).click()
  await expect(page.getByRole('button', { name: 'New run', exact: true })).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: 'Mission replay', exact: true }).click()
  await expect(page.getByRole('slider', { name: 'Replay time' })).toBeVisible()
  await page.getByRole('button', { name: 'Next finding', exact: true }).click()
  await expect(page.locator('.finding-list button').first()).toBeVisible()
  await page.getByRole('combobox', { name: 'Playback speed' }).selectOption('2')
  await page.getByRole('button', { name: 'Play recording', exact: true }).click()
  await expect(page.getByRole('button', { name: 'Start simulation', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: 'Return to live', exact: true }).click()
  await expect(page.getByText('Stream connected', { exact: true })).toBeVisible()
  const exported = await api<{
    route_version: number
    state: string
    findings: { status: string; media: unknown[] }[]
  }>('/api/runs/' + rid + '/export?format=json')
  expect(exported.route_version).toBe(2)
  expect(exported.state).toBe('aborted')
  expect(exported.findings[0].status).toBe('reviewed')
  expect(exported.findings[0].media).toHaveLength(2)
  expect(faults).toEqual([])
})
test('keyboard navigation and the mobile 2D fallback remain usable', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.addInitScript(() => {
    const original = HTMLCanvasElement.prototype.getContext
    HTMLCanvasElement.prototype.getContext = function (this: HTMLCanvasElement, kind, ...args) {
      if (String(kind).includes('webgl')) return null
      return Reflect.apply(original, this, [kind, ...args])
    } as typeof original
  })
  await page.goto('/')
  await expect(page.getByText('Skip to workspace')).toBeAttached()
  await page.keyboard.press('Tab')
  await expect(page.getByText('Skip to workspace')).toBeFocused()
  await page.keyboard.press('Enter')
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.getByRole('button', { name: 'Diagnostics', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Browser stream' })).toBeVisible()
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await page.getByRole('button', { name: 'Mission overview', exact: true }).click()
  await page.getByRole('button', { name: 'Split', exact: true }).click()
  await expect(page.locator('.leaflet-container')).toBeVisible()
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})
