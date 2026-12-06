import { chromium } from '@playwright/test'
import { readFile, writeFile } from 'node:fs/promises'

const mode = process.argv[2]
if (!['ros2', 'gazebo'].includes(mode)) throw new Error('Expected ros2 or gazebo')
const path = '../../docs/evidence/' + mode + '-capture.json'
const report = JSON.parse(await readFile(path, 'utf8'))
const browser = await chromium.launch({ channel: 'chrome' })
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } })
  const errors = []
  page.on('pageerror', (err) => errors.push(err.message))
  await page.goto(report.url)
  const source = mode === 'ros2' ? 'ROS 2 odometry' : 'Gazebo via ROS 2'
  await page.getByText(source, { exact: true }).first().waitFor()
  await page.locator('.asset-icon.air').waitFor()
  await page.locator('.asset-icon.ground').waitFor()
  if (await page.getByRole('button', { name: 'Start simulation', exact: true }).count()) {
    throw new Error('Historical telemetry source exposed a vehicle command')
  }
  await page.getByRole('button', { name: 'Mission replay', exact: true }).click()
  const slider = page.getByRole('slider', { name: 'Replay time' })
  await slider.waitFor()
  const at = Math.floor(Number(await slider.getAttribute('max')) / 100) * 50
  await slider.fill(String(at))
  await page.locator('.asset-icon.air').waitFor()
  await page.getByRole('button', { name: 'Split', exact: true }).click()
  await page.waitForFunction(() => window.__terrainGPU?.().calls > 0)
  const stats = page.locator('.telemetry-stats')
  await page.getByRole('button', { name: /Rover 01/ }).click()
  await page.waitForFunction(() =>
    document.querySelector('.asset-card.active')?.textContent.includes('Rover'),
  )
  const first = await stats.innerText()
  if (mode === 'gazebo' && !first.includes('—')) throw Error('Absent battery should be displayed as unknown')
  const snapshot = await page.locator('.asset-icon.ground').getAttribute('style')
  await page.screenshot({ path: '../../docs/evidence/' + mode + '-replay.png' })
  await page.reload()
  await slider.waitFor()
  await slider.fill(String(at))
  await page.getByRole('button', { name: /Rover 01/ }).click()
  await page.waitForFunction(
    (expected) => document.querySelector('.asset-icon.ground')?.getAttribute('style') === expected,
    snapshot,
  )
  if ((await stats.innerText()) !== first || errors.length)
    throw Error('Reloaded recording changed or a renderer failed')
  await page.getByRole('button', { name: 'Return to live', exact: true }).click()
  await page.getByText('Stream connected', { exact: true }).waitFor()
  report.browser = {
    version: browser.version(),
    headless: true,
    source,
    seekMs: at,
    reloadedSelection: 'ugv-01',
    sameMapPosition: true,
    sameTelemetry: true,
    splitSceneRendered: true,
    pageErrors: errors,
  }
  await writeFile(path, JSON.stringify(report, null, 2) + '\n')
  console.log(mode, 'split replay, refresh, absent battery and return to current snapshot verified')
} finally {
  await browser.close()
}
