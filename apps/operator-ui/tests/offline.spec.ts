import { test, expect } from '@playwright/test'

// Prepare a real, short, immutable recording. Only the browser transport is interrupted.
test('offline replay and refresh reconstruct the same fixed recording', async ({
  page,
  context,
  request,
}) => {
  await request.post('/api/session', { data: { role: 'operator' } })
  const { epoch } = await (await request.post('/api/session/mode', { data: { mode: 'live' } })).json()
  const mission = await (
    await request.post('/api/missions', { data: { name: 'Recorded bridge inspection' } })
  ).json()
  const run = await (await request.post('/api/missions/' + mission.id + '/runs', { data: {} })).json()
  const base = '/api/runs/' + run.id
  async function command(action: string) {
    const state = await (await request.get(base)).json()
    const result = await request.post(base + '/commands', {
      data: {
        action,
        expected_version: state.control_version,
        expires_at: new Date(Date.now() + 25000).toISOString(),
        mode: 'live',
        idempotency_key: crypto.randomUUID(),
        session_epoch: epoch,
      },
    })
    expect((await result.json()).status).toBe('accepted')
  }
  await command('start')
  await expect
    .poll(async () => (await (await request.get(base + '/findings')).json()).length, { timeout: 30000 })
    .toBeGreaterThan(0)
  await command('abort')
  await expect
    .poll(async () => (await (await request.get(base)).json()).state, { timeout: 15000 })
    .toBe('aborted')
  await page.goto('/missions/' + mission.id + '?view=replay&run=' + run.id)
  const slider = page.getByRole('slider', { name: 'Replay time' })
  const next = page.getByRole('button', { name: 'Next finding', exact: true })
  await expect(slider).toBeVisible()
  await next.click()
  await expect(page.locator('.finding-list button')).toHaveCount(1)
  const readState = async () => ({
    at: await slider.inputValue(),
    values: await page.locator('.telemetry-stats').innerText(),
    marker: await page.locator('.asset-icon.air').getAttribute('style'),
  })
  const first = await readState()
  const end = await slider.getAttribute('max')
  await slider.press('End')
  await expect(slider).toHaveValue(end!)
  const finalState = await readState()
  for (const speed of ['1', '4']) {
    await slider.press('Home')
    await expect(slider).toHaveValue('0')
    await page.getByRole('combobox', { name: 'Playback speed' }).selectOption(speed)
    await page.getByRole('button', { name: 'Play recording' }).click()
    await expect.poll(readState, { timeout: 20000 }).toEqual(finalState)
  }
  await page.reload()
  await next.click()
  await expect.poll(readState).toEqual(first)
  await page.getByRole('button', { name: 'Return to live', exact: true }).click()
  await expect(page.getByText('Stream connected', { exact: true })).toBeVisible()
  await context.setOffline(true)
  await page.getByRole('button', { name: 'Mission replay', exact: true }).click()
  await expect(slider).toBeVisible()
  await next.click()
  await expect.poll(readState).toEqual(first)
  await context.setOffline(false)
  await page.getByRole('button', { name: 'Return to live', exact: true }).click()
  await expect(page.getByText('Stream connected', { exact: true })).toBeVisible()
})
