import { expect, test } from '@playwright/test'
import { PerspectiveCamera, Vector3 } from 'three'
import { readFileSync } from 'node:fs'
import { terrainHeight } from '../src/geo'

// Project two known grid vertices into the real default camera. Each click lands
// on an integer screen pixel, so the picking tolerance depends on the viewport.
test('3D surface picks report the metric distance and height difference', async ({ page }) => {
  await page.goto('/missions/riverside-bridge')
  await page.getByRole('button', { name: '3D', exact: true }).click()
  const canvas = page.locator('.terrain-scene canvas')
  await expect(canvas).toBeVisible()
  await page.getByRole('button', { name: 'Measure model', exact: true }).click()
  await expect.poll(() => page.evaluate(() => window.__terrainGPU?.().calls ?? 0)).toBeGreaterThan(0)
  const bounds = await canvas.boundingBox()
  if (!bounds) throw Error('Missing canvas geometry')
  const site = JSON.parse(readFileSync('public/site/site.json', 'utf8'))
  const heights = JSON.parse(readFileSync('public/site/heightmap.json', 'utf8'))
  const camera = new PerspectiveCamera(51, bounds.width / bounds.height, 1, 4000)
  camera.position.set(480, 640, 610)
  camera.lookAt(0, 0, 0)
  camera.updateMatrixWorld()
  const points = [
    [-180, 80],
    [-110, 100],
  ].map(([east, north]) => new Vector3(east, terrainHeight(east, north, site.grid, heights), -north))
  for (const p of points) {
    const pixel = p.clone().project(camera)
    await canvas.click({
      position: {
        x: Math.round(((pixel.x + 1) * bounds.width) / 2),
        y: Math.round(((1 - pixel.y) * bounds.height) / 2),
      },
    })
  }
  const measurement = page.getByRole('button', { name: /m · Δh/ })
  await expect(measurement).toBeVisible()
  const [length, height] = (await measurement.innerText()).match(/-?\d+(?:\.\d+)?/g)!.map(Number)
  expect(Math.abs(length - points[0].distanceTo(points[1]))).toBeLessThan(9)
  expect(Math.abs(height - (points[1].y - points[0].y))).toBeLessThan(2)
  await page.getByRole('button', { name: '2D', exact: true }).click()
  await expect(page.locator('.leaflet-container')).toBeVisible()
  await expect.poll(() => page.evaluate(() => window.__terrainGPU === undefined)).toBe(true)
})
