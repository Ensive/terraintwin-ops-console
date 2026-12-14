// Run only against the disposable HTTPS profile described in TEAM.md.
import { execFileSync } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { chromium, expect } from '@playwright/test'

const origin = 'https://terrain.localhost:4496'
function admin(...args) {
  return execFileSync('docker', ['exec', 'terrain-team-drill-api-1', 'python', '-m', 'app.team', ...args], {
    encoding: 'utf8',
  }).trim()
}
const workspace = 'team-' + randomUUID()
const accounts = {}
for (const role of ['viewer', 'operator', 'reviewer']) {
  const name = workspace + '-' + role
  const secret = admin('issue', name).split(' ').at(-1)
  admin('grant', name, workspace, role)
  accounts[role] = { name, secret }
}
admin('grant', accounts.viewer.name, 'team-other', 'viewer')
const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL || 'chrome' })
const button = (page, name) => page.getByRole('button', { name, exact: true })
async function signIn(role, ws = workspace) {
  const page = await browser.newPage({ baseURL: origin, ignoreHTTPSErrors: true })
  page.on('pageerror', error => console.error(error.message))
  await page.goto('/')
  await page.getByLabel('Workspace', { exact: true }).fill(ws)
  await page.getByLabel('Access credential').fill(accounts[role].secret)
  await button(page, 'Sign in').press('Enter')
  await expect(page.getByText('Sign out · ' + role)).toBeVisible({ timeout: 15000 })
  return page
}
try {
  const op = await signIn('operator')
  await op.getByLabel('Mission name').fill('Rehearsal')
  await expect(button(op, 'Create mission')).toBeEnabled({timeout:15000})
  await button(op, 'Create mission').press('Enter')
  await button(op, 'New run').click()
  await button(op, 'Start simulation').click()
  await expect(button(op, 'Hold simulation')).toBeVisible({ timeout: 15000 })
  await expect(op.locator('.finding-list button').first()).toBeVisible({ timeout: 20000 })
  await op.locator('.finding-list button').first().click()
  await expect(button(op, 'Mark reviewed')).toBeDisabled()
  await expect
    .poll(() =>
      op
        .locator('dialog img')
        .first()
        .evaluate((img) => img.naturalWidth),
    )
    .toBeGreaterThan(0)
  const media = await op.locator('dialog img').first().getAttribute('src')
  const link = op.url()
  const viewer = await signIn('viewer')
  await viewer.goto(link)
  await expect(button(viewer, 'Mark reviewed')).toBeDisabled()
  await expect(viewer.locator('input[type=file]')).toHaveCount(0)
  const review = await signIn('reviewer')
  await review.goto(link)
  await expect(button(review, 'Mark reviewed')).toBeEnabled({timeout:15000})
  await button(review, 'Mark reviewed').press('Enter')
  await expect(button(review, 'Reopen')).toBeVisible()
  const outsider = await signIn('viewer', 'team-other')
  for (const [page, status] of [
    [viewer, 200],
    [outsider, 404],
  ]) {
    expect(await page.evaluate(async (url) => (await fetch(url)).status, media)).toBe(status)
  }
  admin('revoke', accounts.viewer.name, workspace)
  await expect(viewer.getByLabel('Access credential')).toBeVisible({ timeout: 15000 })
  expect(await viewer.evaluate(async (url) => (await fetch(url)).status, media)).toBe(401)
  await expect(op.getByText('Sign out · operator')).toBeVisible()
  console.log(
    'Team browser passed. Operator started a run, reviewer changed the finding, viewer lost access, other workspace direct media returned 404.',
  )
} finally {
  await browser.close()
}
