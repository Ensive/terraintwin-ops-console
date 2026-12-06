import { describe, expect, it } from 'vitest'
import { fromLeaflet, sceneYaw, terrainHeight, toGeo, toLeaflet, toLocal, toScene } from './geo'
import site from '../public/site/site.json'
import heights from '../public/site/heightmap.json'
import type { GeoPoint } from './geo'

describe('Riverside coordinate contract', () => {
  const origin: GeoPoint = [-122.42, 45.55]
  const location: GeoPoint = [-122.41871721760232, 45.550449157642056]
  it('places a marker on the same geographic raster and scene sample', () => {
    const [east, north] = toLocal(location, origin)
    expect(east).toBeCloseTo(100, 6)
    expect(north).toBeCloseTo(50, 6)
    expect(toGeo(100, 50, origin)).toEqual(location)
    expect(toLeaflet(location)).toEqual([location[1], location[0]])
    expect(fromLeaflet({ lat: location[1], lng: location[0] })).toEqual(location)
    const ground = terrainHeight(east, north, site.grid, heights)
    expect(ground).toBeCloseTo(0.001, 6)
    const [x, y, z] = toScene(east, north, ground + 26)
    expect(x).toBeCloseTo(100, 6)
    expect(y).toBeCloseTo(26.001, 6)
    expect(z).toBeCloseTo(-50, 6)
  })
  it('interpolates heights on the exact scene triangles across the cell diagonal', () => {
    const grid = { north_min: 0, east_min: 0, step_m: 10, rows: 2, cols: 2 }
    const surface = [
      [0, 1],
      [2, 10],
    ]
    expect(terrainHeight(2, 3, grid, surface)).toBeCloseTo(0.8, 8)
    expect(terrainHeight(8, 7, grid, surface)).toBeCloseTo(5.7, 8)
    expect(terrainHeight(4, 6, grid, surface)).toBeCloseTo(1.6, 8)
  })
  it('rotates a north-facing model clockwise with geographic heading', () => {
    for (const [heading, east, z] of [
      [0, 0, -1],
      [90, 1, 0],
      [180, 0, 1],
      [270, -1, 0],
    ]) {
      const yaw = sceneYaw(heading)
      expect(-Math.sin(yaw)).toBeCloseTo(east, 8)
      expect(-Math.cos(yaw)).toBeCloseTo(z, 8)
    }
  })
})
