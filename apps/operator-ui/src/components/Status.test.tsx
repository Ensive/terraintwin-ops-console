// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen, fireEvent } from '@testing-library/react'
import { CommandFeedback, HistoricalBanner, Quality } from './Status'
afterEach(cleanup)
describe('operator state semantics', () => {
  it('distinguishes missing, stale and estimated positions', () => {
    const quality = render(<Quality />)
    expect(screen.getByText('Awaiting pose')).toBeTruthy()
    quality.rerender(<Quality source="gnss" ageMs={9000} />)
    expect(screen.getByText('Stale · 9s')).toBeTruthy()
    quality.rerender(<Quality source="estimated" ageMs={100} />)
    expect(screen.getByText('estimated')).toBeTruthy()
  })
  it('keeps acceptance distinct from simulator application', () => {
    render(<CommandFeedback status="accepted" reason="Waiting for edge" />)
    expect(screen.getByRole('status').textContent).toContain('accepted')
    expect(screen.queryByText(/applied/)).toBeNull()
  })
  it('provides an explicit replay exit', () => {
    const live = vi.fn()
    render(<HistoricalBanner onLive={live} />)
    fireEvent.click(screen.getByRole('button', { name: 'Return to live' }))
    expect(live).toHaveBeenCalledOnce()
  })
})
