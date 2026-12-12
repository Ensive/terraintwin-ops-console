import { useEffect, useRef } from 'react'
import type { Trace } from '../data/model'
import uPlot from 'uplot'
import 'uplot/dist/uPlot.min.css'
export function TelemetryChart({ series, latest }: { series: Trace; latest: number }) {
  const host = useRef<HTMLDivElement>(null),
    plot = useRef<uPlot | null>(null)
  useEffect(() => {
    if (!host.current) return
    const node = host.current
    const chart = new uPlot(
      {
        width: Math.max(20, node.clientWidth),
        height: 45,
        padding: [5, 0, 3, 0],
        scales: { x: { time: false } },
        axes: [{ show: false }, { show: false }],
        cursor: { show: false },
        legend: { show: false },
        series: [
          {},
          {
            stroke: '#b9e66c',
            fill: 'rgba(166,204,106,.09)',
            width: 1.75,
            spanGaps: false,
            points: { show: false },
          },
        ],
      },
      [[], []],
      node,
    )
    plot.current = chart
    const observer = new ResizeObserver(() =>
      chart.setSize({ width: Math.max(20, node.clientWidth), height: 45 }),
    )
    observer.observe(node)
    return () => {
      observer.disconnect()
      chart.destroy()
      plot.current = null
    }
  }, [])
  useEffect(() => plot.current?.setData([series.map((s) => s[0]), series.map((s) => s[1])]), [series])
  return (
    <div
      ref={host}
      role="img"
      aria-label={
        series.length
          ? 'Recent sampled altitude, latest ' + latest.toFixed(1) + ' metres'
          : 'No altitude samples'
      }
      className="chart"
    />
  )
}
