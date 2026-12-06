import { test, expect } from '@playwright/test'
import path from 'node:path'
test('saved route to reviewed media, recorded replay and persisted export', async ({ page, request }) => {
  await request.post('/api/session', { data: { role: 'operator' } })
  const mission = await (
    await request.post('/api/missions', {
      data: { name: 'Riverside acceptance survey' },
    })
  ).json()
  const faults: string[] = []
  page.on('pageerror', (e) => faults.push(e.message))
  await page.goto('/missions/' + mission.id)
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
  const rid = (await (await request.get('/api/missions/' + mission.id + '/runs')).json())[0].id
  await expect
    .poll(
      async () =>
        Object.keys((await (await request.get('/api/runs/' + rid + '/snapshot')).json()).assets).length,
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
  const exported = await (await request.get('/api/runs/' + rid + '/export?format=json')).json()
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
  await page.goto('/missions/riverside-bridge')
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
