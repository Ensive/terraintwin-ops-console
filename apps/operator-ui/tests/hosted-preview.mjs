import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { chromium, expect } from '@playwright/test'
import { preview } from 'vite'

// Serve the already-built, backend-free artifact. Disable the usual local Vite proxy.
const remote = process.env.PREVIEW_SMOKE_URL
const proxyConfig = readFileSync(new URL('../../../deploy/Caddyfile', import.meta.url), 'utf8')
const [, contentPolicy] = proxyConfig.match(/^\s*Content-Security-Policy "([^"]+)"$/m)
const server = remote ? null : await preview({
  configFile: false,
  root: fileURLToPath(new URL('../', import.meta.url)),
  preview: { host: '127.0.0.1', port: 0, headers: { 'Content-Security-Policy': contentPolicy } },
})
const origin = remote ? new URL(remote).origin : 'http://127.0.0.1:' + server.httpServer.address().port
const unexpected = []
server?.httpServer.on('request', (req) => {
  if (req.method !== 'GET' || req.url.startsWith('/api/')) unexpected.push([req.method, req.url])
})
server?.httpServer.on('upgrade', (req) => unexpected.push(['websocket', req.url]))
let browser
try {
  browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' })
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  context.on('request', (request) => {
    if (/^https?:/.test(request.url())) {
      const url = new URL(request.url())
      if (url.origin !== origin || request.method() !== 'GET' || url.pathname.startsWith('/api/'))
        unexpected.push([request.method(), request.url()])
    }
  })
  const page = await context.newPage()
  page.on('websocket', (socket) => unexpected.push(['websocket', socket.url()]))
  const errors = []
  page.on('pageerror', (err) => errors.push(err.message))
  await page.goto(origin)
  await expect(page.getByText('Read-only mission replay', { exact: true })).toBeVisible()
  const time = page.getByRole('slider', { name: 'Replay time' })
  await expect(time).toHaveValue('2550')
  await expect(page.locator('.asset-icon')).toHaveCount(2)
  // Both vehicles have a recorded 75.6° heading at this checkpoint.
  for (const marker of await page.locator('.asset-icon span').all()) {
    const heading = await marker.evaluate((element) => {
      const rotation = new DOMMatrixReadOnly(getComputedStyle(element).transform)
      return Math.atan2(rotation.b, rotation.a) * 180 / Math.PI
    })
    assert(Math.abs(heading - 75.6) < 0.1, 'Expected recorded heading under CSP; got ' + heading)
  }
  await page.getByRole('button', { name: 'Split', exact: true }).click()
  await expect(page.locator('.terrain-views canvas').last()).toBeVisible()
  const debris = page.locator('.finding-list button').filter({ hasText: 'Debris' })
  await debris.click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Mark reviewed' })).toBeDisabled()
  assert(await page.locator('dialog img').evaluate((img) => img.complete && img.naturalWidth > 0))
  await page.reload()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.getByRole('button', { name: 'Close finding' }).click()
  await page.getByRole('button', { name: 'Next finding', exact: true }).click()
  await expect(time).toHaveValue('18900')
  await expect(page.locator('.finding-list button')).toHaveCount(2)
  await time.press('Home')
  await expect(time).toHaveValue('0')
  await expect(page.locator('.finding-list button')).toHaveCount(0)
  await page.getByRole('button', { name: 'Play recording' }).click()
  await expect.poll(async () => Number(await time.inputValue())).toBeGreaterThan(0)
  await page.getByRole('button', { name: 'Pause playback' }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(time).toBeVisible()
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth))
  await expect(page.getByRole('button', { name: /Start simulation|Return to live/ })).toHaveCount(0)
  assert.deepEqual(errors, [])
  assert.deepEqual(unexpected, [])
  console.log(
    'Hosted replay passed: two assets, split terrain, attached media, deep-link reload, seek/play, mobile. Zero API, WebSocket, mutation or external requests.',
  )
} finally {
  await browser?.close()
  if (server) await new Promise((resolve) => server.httpServer.close(resolve))
}
