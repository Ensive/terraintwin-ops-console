import type { Recorded } from './model'

// A discontinuity is provisional. Only an explicit edge gap establishes permanent loss.
export class SourceSequences {
  private latest = new Map<string, number>()
  jumps = 0
  reordered = 0
  track(event: Recorded) {
    if (event.source_id === 'authority') return // authority sequence shares the ingestion cursor
    const key = JSON.stringify([event.source_id, event.source_epoch])
    const high = this.latest.get(key)
    if (high === undefined) {
      if (this.latest.size === 128) this.latest.delete(this.latest.keys().next().value!)
      this.latest.set(key, event.source_sequence)
      return
    }
    if (event.source_sequence > high + 1) this.jumps++
    if (event.source_sequence < high) this.reordered++
    this.latest.set(key, Math.max(high, event.source_sequence))
  }
}
