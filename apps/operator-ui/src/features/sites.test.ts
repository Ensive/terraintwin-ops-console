import { describe, expect, it } from 'vitest'
import { toLeaflet, toLocal, toScene, terrainHeight } from '../geo'
import { siteAsset, templates } from './sites'
import v1 from '../../public/site/trail/trail-v1/site.json'
import heights from '../../public/site/trail/trail-v1/heightmap.json'
import v2 from '../../public/site/trail/trail-v2/site.json'
import culvert from '../../public/site/culvert/culvert-v1/site.json'
import deck from '../../public/site/culvert/culvert-v1/heightmap.json'
import packs from '../../public/site/packs.json'
import type { Point } from './models'

describe('offline terrain contracts', () => {
  it('resolves every template and rejects unavailable versions', () => {
    for (const template of templates) {
      expect(packs[template.terrain_version as keyof typeof packs].id).toBe(template.site_id)
    }
    expect(siteAsset(v1, 'terrain.jpg')).toBe('trail/trail-v1/terrain.jpg')
    expect(siteAsset(v2, 'heightmap.json')).toBe('trail/trail-v2/heightmap.json')
    expect(() => siteAsset({ ...v1, version: 'trail-v3' }, 'terrain.jpg')).toThrow()
  })
  it('maps known NAIP/3DEP coordinates to Leaflet and Three.js and carries the explicit crossing deck', () => {
    for (const [lon, lat, e, n, h] of [
      [-75.45017428891288, 40.093840673886355, -100, -40, 69.15344],
      [-75.44782571108712, 40.09455932611365, 100, 40, 55.18522],
    ]) {
      expect(toLeaflet([lon, lat])).toEqual([lat, lon])
      const [east, north] = toLocal([lon, lat], v1.origin as Point)
      const up = terrainHeight(east, north, v1.grid, heights)
      const [x, y, z] = toScene(east, north, up)
      expect(x).toBeCloseTo(e, 3)
      expect(z).toBeCloseTo(-n, 3)
      expect(Math.abs(y + v1.origin_navd88_m - h)).toBeLessThan(0.2)
    }
    expect(Math.abs(terrainHeight(0, 0, culvert.grid, deck) + culvert.origin_navd88_m - 64.524)).toBeLessThan(
      0.001,
    )
  })
})
