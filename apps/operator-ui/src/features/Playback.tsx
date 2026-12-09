import { useState } from 'react'
import { ChevronFirst, ChevronLast, Pause, Play } from 'lucide-react'
import { pauseReplay, playReplay, setReplay, type Frame } from '../data/telemetry'
import { timecode, type Finding, type Run } from './models'
export function Playback({
  frame,
  findings,
  runs,
  runId,
  onRun,
}: {
  frame: Frame
  findings: Finding[]
  runs: Run[]
  runId: string
  onRun?: (id: string) => void
}) {
  const [speed, setSpeed] = useState(1)
  const times = findings.map((f) => f.sim_time_ms).sort((a, b) => a - b)
  return (
    <section className="playback" aria-label="Recorded playback">
      <div className="playback-top">
        <h2>Recording playback</h2>
        {onRun && (
          <select aria-label="Recorded run" value={runId} onChange={(e) => onRun(e.target.value)}>
            {runs.map((r) => (
              <option key={r.id} value={r.id}>
                {r.id.slice(0, 12)} · {r.state}
              </option>
            ))}
          </select>
        )}
      </div>
      <div className="playback-controls">
        <button
          className="icon-btn"
          aria-label="Previous finding"
          disabled={!times.some((t) => t < frame.timeMs)}
          onClick={() => setReplay(times.filter((t) => t < frame.timeMs).at(-1)!)}
        >
          <ChevronFirst size={15} />
        </button>
        <button
          className="icon-btn primary"
          aria-label={frame.playing ? 'Pause playback' : 'Play recording'}
          onClick={() => (frame.playing ? pauseReplay() : playReplay(speed))}
        >
          {frame.playing ? <Pause size={15} /> : <Play size={15} />}
        </button>
        <button
          className="icon-btn"
          aria-label="Next finding"
          disabled={!times.some((t) => t > frame.timeMs)}
          onClick={() => setReplay(times.find((t) => t > frame.timeMs)!)}
        >
          <ChevronLast size={15} />
        </button>
        <time>{timecode(frame.timeMs)}</time>
        <input
          type="range"
          min={0}
          step={50}
          max={Math.max(1, frame.durationMs)}
          value={frame.timeMs}
          aria-label="Replay time"
          onChange={(e) => setReplay(Number(e.target.value))}
        />
        <time>{timecode(frame.durationMs)}</time>
        <select
          aria-label="Playback speed"
          value={speed}
          onChange={(e) => {
            const s = Number(e.target.value)
            setSpeed(s)
            if (frame.playing) playReplay(s)
          }}
        >
          {[0.5, 1, 2, 4, 8].map((n) => (
            <option key={n} value={n}>
              {n}×
            </option>
          ))}
        </select>
      </div>
      <p>
        Event-time reconstruction includes received backfill. Revision {frame.replayRevision ?? '—'} ·{' '}
        {frame.metrics.cacheEvents.toLocaleString()} events loaded · {frame.metrics.gaps} recorded gaps.
      </p>
    </section>
  )
}
