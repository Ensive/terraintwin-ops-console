import { expect, test } from 'vitest'
import { deviceLink } from './contact'
test('device reachability needs an actual fresh device report', () => {
  const timestamp = '2026-01-01T00:00:00Z'
  const start = Date.parse(timestamp)
  expect(deviceLink(null, start)).toBe('Unknown')
  expect(deviceLink(timestamp, start + 4999)).toBe('Available')
  expect(deviceLink(timestamp, start + 5000)).toBe('Stale')
})
