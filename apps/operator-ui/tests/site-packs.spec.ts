import { test, expect } from '@playwright/test'

for (const pack of [
  { id: 'trail', version: 'trail-v1', name: 'Post-storm recreational trail · v1', seed: 4101 },
  { id: 'culvert', version: 'culvert-v1', name: 'Rural drainage culvert', seed: 7101 },
]) {
  test(pack.name + ' · two seed runs, decisions and fixed-revision replay', async ({ page, baseURL }) => {
    test.setTimeout(150000)
    const origin = new URL(baseURL!).origin
    // Keep requests in the signed-in, same-origin browser, including on the
    // loopback TLS profile where Node may not resolve the localhost subdomain.
    const readJSON = async (path: string, data?: object) =>
      page.evaluate(
        async ({ path, data }) => {
          const response = await fetch(
            path,
            data
              ? {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify(data),
                }
              : {},
          )
          if (!response.ok) throw new Error(path + ' returned ' + response.status)
          return response.json()
        },
        { path, data },
      )
    const external: string[] = []
    page.on('request', (req) => {
      const url = new URL(req.url())
      if ((url.protocol === 'https:' || url.protocol === 'http:') && url.origin !== origin)
        external.push(url.origin)
    })
    await page.goto('/?view=library')
    await page.getByLabel('Mission name').fill('Rehearsal ' + pack.version)
    await page.getByLabel('Terrain site').selectOption({ label: pack.name })
    const started = Date.now()
    const created = page.waitForResponse(
      (r) => r.request().method() === 'POST' && r.url().endsWith('/api/missions'),
    )
    const button = (name: string) => page.getByRole('button', { name, exact: true })
    await button('Create mission').click()
    const mission = await (await created).json()
    expect(mission).toMatchObject({ site_id: pack.id, terrain_version: pack.version })
    const prefix = '/site/' + pack.id + '/' + pack.version + '/'
    const tile = page.locator('img.leaflet-image-layer[src$="' + prefix + 'terrain.jpg"]')
    await expect
      .poll(() =>
        tile.evaluateAll((img) => img.length === 1 && (img[0] as HTMLImageElement).naturalWidth > 0),
      )
      .toBe(true)
    const mapMs = Date.now() - started
    await button('Split').click()
    const canvas = page.locator('.terrain-scene canvas')
    await expect(canvas).toBeVisible()
    await expect.poll(() => page.evaluate(() => window.__terrainGPU?.().textures ?? 0)).toBeGreaterThan(0)
    console.log(pack.version, { mapMs, splitMs: Date.now() - started })
    await expect(page.getByLabel('Inspection briefing')).toContainText('Historical USDA NAIP')
    const captures: number[][] = []
    for (const [label, state] of [
      ['Defer for handover', 'deferred'],
      ['Close incomplete', 'closed_incomplete'],
    ]) {
      await button('New run').click()
      await button('Start simulation').click({ timeout: 20000 })
      await expect(button('Hold simulation')).toBeVisible({ timeout: 10000 })
      const rationale = page.getByLabel('Decision rationale')
      await expect(rationale).toBeVisible({ timeout: 30000 })
      await rationale.fill('Checkpoint obscured by synthetic debris')
      await button(label).press('Enter')
      await expect(page.locator('.checkpoint summary')).toContainText(state.replaceAll('_', ' '))
      await button('Abort').click({ timeout: 20000 })
      await button('Confirm abort').click({ timeout: 20000 })
      await expect(button('New run')).toBeVisible({ timeout: 15000 })
      const rid = new URL(page.url()).searchParams.get('run')
      expect(rid).toBeTruthy()
      const report = () => readJSON('/api/runs/' + rid + '/export')
      await expect
        .poll(
          async () =>
            (await report()).coverage?.map(
              (row: { image_and_fix_present: boolean }) => row.image_and_fix_present,
            ),
          { timeout: 15000 },
        )
        .toEqual([true, true])
      const data = await report()
      expect(data).toMatchObject({
        site_id: pack.id,
        terrain_version: pack.version,
        seed: pack.seed,
        state: 'aborted',
      })
      expect(data.coverage).toMatchObject([
        { evidence_complete: false, assessment: 'obscured · unverified', decision: state },
        { evidence_complete: true, assessment: 'available for review' },
      ])
      expect(data.decisions.at(-1).state).toBe(state)
      expect(data.provenance).toContain('USGS 3DEP')
      captures.push(data.findings.map((row: { sim_time_ms: number }) => row.sim_time_ms))
      await button('Mission replay').click()
      const slider = page.getByRole('slider', { name: 'Replay time' })
      const end = async () => {
        await expect(page.locator('.playback')).toContainText('Revision ' + data.revision + ' ·', {
          timeout: 15000,
        })
        await slider.press('End')
        await expect(page.locator('.checkpoint summary')).toContainText(state.replaceAll('_', ' '))
        await expect(rationale).toHaveCount(0)
        await expect(tile).toBeVisible()
        await expect(page.locator('.finding-list button')).toHaveCount(2)
        return [
          await slider.inputValue(),
          await page.locator('.telemetry-stats').innerText(),
          await page.locator('.checkpoint summary').innerText(),
        ]
      }
      const final = await end()
      if (pack.id === 'trail' && state === 'deferred') {
        const bookmark = page.url()
        await button('Return to live').click()
        await expect(button('New run')).toBeEnabled()
        const other = await readJSON('/api/missions', {
          name: 'Updated exercise',
          site_id: 'trail',
          terrain_version: 'trail-v2',
        })
        await page.goto('/missions/' + other.id)
        await expect(
          page.locator('img.leaflet-image-layer[src$="/trail/trail-v2/terrain.jpg"]'),
        ).toBeVisible()
        await page.goto(bookmark)
      }
      await page.reload()
      expect(await end()).toEqual(final)
      if (pack.id === 'trail' && state === 'closed_incomplete') {
        const pattern = '**/trail/trail-v1/site.json'
        await page.route(pattern, (route) => route.abort())
        await page.reload()
        await expect(page.getByText(/Restore that exact pack/)).toBeVisible()
        await expect(tile).toHaveCount(0)
        await page.unroute(pattern)
        await page.reload()
        expect(await end()).toEqual(final)
      }
      await button('Return to live').click()
    }
    expect(captures[1]).toEqual(captures[0])
    expect(external).toEqual([])
  })
}
