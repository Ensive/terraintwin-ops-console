/** All geographic positions use longitude, latitude. Only Leaflet expects the inverse. */
export type GeoPoint = readonly [number, number]
export interface TerrainGrid {
  east_min: number
  north_min: number
  step_m: number
  rows: number
  cols: number
}
const radians = Math.PI / 180
const radius = 6378137

export function toLocal(point: GeoPoint, origin: GeoPoint): [number, number] {
  return [
    (point[0] - origin[0]) * radians * radius * Math.cos(origin[1] * radians),
    (point[1] - origin[1]) * radians * radius,
  ]
}
export function toGeo(east: number, north: number, origin: GeoPoint): [number, number] {
  return [
    origin[0] + east / (radians * radius * Math.cos(origin[1] * radians)),
    origin[1] + north / (radians * radius),
  ]
}
export function toLeaflet(point: GeoPoint): [number, number] {
  return [point[1], point[0]]
}
export function fromLeaflet(point: { lat: number; lng: number }): [number, number] {
  return [point.lng, point.lat]
}
export function toScene(east: number, north: number, up: number): [number, number, number] {
  return [east, up, -north]
}
export function sceneYaw(headingDeg: number): number {
  return -headingDeg * radians
}
export function terrainHeight(east: number, north: number, grid: TerrainGrid, heights: number[][]): number {
  const x = Math.max(0, Math.min(grid.cols - 1, (east - grid.east_min) / grid.step_m))
  const y = Math.max(0, Math.min(grid.rows - 1, (north - grid.north_min) / grid.step_m))
  const col = Math.floor(x),
    row = Math.floor(y),
    dx = x - col,
    dy = y - row
  const c1 = Math.min(grid.cols - 1, col + 1),
    r1 = Math.min(grid.rows - 1, row + 1)
  // Surface geometry splits each quad along the southeast-to-northwest diagonal.
  if (dx + dy <= 1) return (1 - dx - dy) * heights[row][col] + dx * heights[row][c1] + dy * heights[r1][col]
  return (dx + dy - 1) * heights[r1][c1] + (1 - dy) * heights[row][c1] + (1 - dx) * heights[r1][col]
}
