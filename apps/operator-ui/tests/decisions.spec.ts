import { test, expect } from '@playwright/test'

for (const [button, state] of [
  ['Repeat capture', 'applied'],
  ['Defer for handover', 'deferred'],
  ['Close incomplete', 'closed_incomplete'],
  ['Wait', 'expired'],
]) {
  test('incomplete evidence · ' + state, async ({ page, context, baseURL }) => {
    test.setTimeout(180000)
    if (new URL(baseURL!).hostname !== '127.0.0.1') throw Error('Use an isolated demo')
    const api = page.request
    const login = await api.post('/api/session', { data: { role: 'operator' } })
    expect((await login.json()).deployment).toBe('local')
    const mission = await (await api.post('/api/missions', { data: { name: 'Checkpoint ' + state } })).json()
    const run = await (
      await api.post('/api/missions/' + mission.id + '/runs', { data: { expected_revision: 1 } })
    ).json()
    const path = '/api/runs/' + run.id
    await page.goto('/missions/' + mission.id + '?run=' + run.id)
    await page.getByRole('button', { name: 'Start simulation', exact: true }).click()
    const queue = page.getByRole('region', { name: 'Inspection decisions' })
    await expect(queue.locator('summary')).toContainText('open', { timeout: 25000 })
    const initial = await (await api.get(path + '/decisions')).json()
    expect(initial).toHaveLength(1)
    if (state !== 'expired') {
      await queue.getByLabel('Decision rationale').fill('Review obstructed image')
      const choose = queue.getByRole('button', { name: button, exact: true })
      if (state === 'applied') {
        let posts = 0
        await page.route('**' + path + '/decisions/*', async (route) => {
          posts++
          const reply = await route.fetch()
          expect(reply.ok()).toBeTruthy()
          await route.abort()
        })
        await context.setOffline(true)
        await choose.click()
        await expect(queue.getByRole('alert')).toContainText('Offline')
        await context.setOffline(false)
        await page.waitForTimeout(1000)
        expect(posts).toBe(0)
        await choose.focus()
        await page.keyboard.press('Enter')
        await expect(queue.locator('summary')).toContainText('applied', { timeout: 20000 })
        expect(posts).toBe(1)
      } else if (state === 'deferred') {
        // Withhold the updated queue to exercise explicit retry after commit.
        const requests: string[] = []
        let resume!: () => void
        const pause = new Promise<void>((resolve) => {
          resume = resolve
        })
        await page.route('**' + path + '/decisions', async (route) => {
          await pause
          await route.continue()
        })
        await page.route('**' + path + '/decisions/*', async (route) => {
          requests.push(route.request().postData()!)
          const reply = await route.fetch()
          expect(reply.ok()).toBeTruthy()
          if (requests.length === 1) await route.abort()
          else await route.fulfill({ response: reply })
        })
        await choose.click()
        const retry = queue.getByRole('button', { name: 'Retry original decision' })
        await expect(retry).toBeVisible()
        await expect(choose).toBeDisabled()
        await retry.click()
        await expect.poll(() => requests.length).toBe(2)
        expect(requests[1]).toEqual(requests[0])
        resume()
      } else await choose.click()
    }
    await expect
      .poll(async () => (await (await api.get(path + '/decisions')).json()).at(-1).state, {
        timeout: 140000,
        intervals: [500, 1000, 2000],
      })
      .toBe(state)
    await expect(queue.locator('summary')).toContainText(state.replaceAll('_', ' '))
    const report = await (await api.get(path + '/export')).json()
    const last = report.decisions.at(-1)
    expect(last.detail.coverage).toBe('unverified')
    if (state === 'applied') {
      expect(
        report.findings.filter((f: { id: string }) => f.id === last.detail.repeat_finding_id),
      ).toHaveLength(1)
      expect(report.decisions.map((d: { state: string }) => d.state)).toEqual([
        'open',
        'approved',
        'requested',
        'accepted',
        'applied',
      ])
    }
    if (await page.getByRole('button', { name: 'Abort', exact: true }).count()) {
      await page.getByRole('button', { name: 'Abort', exact: true }).click()
      await page.getByRole('button', { name: 'Confirm abort', exact: true }).click()
      await expect(page.getByRole('button', { name: 'New run', exact: true })).toBeVisible({ timeout: 15000 })
    }
    await page.getByRole('button', { name: 'Mission replay', exact: true }).click()
    const clock = page.getByRole('slider', { name: 'Replay time' })
    await clock.focus()
    await page.keyboard.press('End')
    await expect(queue.locator('summary')).toContainText(state.replaceAll('_', ' '))
    await queue.locator('summary').click()
    await expect(queue.getByLabel('Decision rationale')).toHaveCount(0)
    if (state !== 'expired') await expect(queue).toContainText('Review obstructed image')
    await expect(queue).toContainText('Defer for handover')
    await expect(queue).toContainText('Close incomplete')
    await clock.focus()
    await page.keyboard.press('Home')
    await expect(queue).toHaveCount(0)
  })
}
