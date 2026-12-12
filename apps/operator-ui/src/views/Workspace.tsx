import { lazy, memo, Suspense, useState } from 'react'
import {
  Activity,
  ArrowDownToLine,
  ArrowUpRight,
  Box,
  Clock3,
  Columns2,
  Compass,
  Plane as Drone,
  Flag,
  Layers3,
  Map,
  MapPin,
  Radio,
  Route,
  ScanLine,
  Truck,
} from 'lucide-react'
import TerrainMap, { type TerrainProps } from './TerrainMap'
import { Panel, RendererBoundary } from '../components/Panel'
import { EmptyFindings, Quality, Status } from '../components/Status'
import { TelemetryChart } from '../components/TelemetryChart'
import {
  distance,
  sourceName,
  timecode,
  type Finding,
  type Mission,
  type Run,
  type Site,
} from '../features/models'
import { lastKnown } from '../data/model'
import type { useTelemetry } from '../data/telemetry'
import { useOperator } from '../features/operator'
const TerrainScene = lazy(() => import('./TerrainScene'))
type Frame = ReturnType<typeof useTelemetry>
function MapModes() {
  const view = useOperator((s) => s.view)
  return (
    <div className="segmented" aria-label="Terrain view">
      {(
        [
          ['map', '2D', Map],
          ['split', 'Split', Columns2],
          ['scene', '3D', Box],
        ] as const
      ).map(([v, t, Icon]) => (
        <button key={v} aria-pressed={view === v} onClick={() => useOperator.setState({ view: v })}>
          <Icon size={13} />
          {t}
        </button>
      ))}
    </div>
  )
}
export const TerrainPanel = memo(function TerrainPanel(props: TerrainProps) {
  const view = useOperator((s) => s.view)
  return (
    <Panel
      title="Terrain overview"
      kicker={
        <>
          <Layers3 size={12} /> Geospatial workspace
        </>
      }
      action={<MapModes />}
      className="terrain-panel"
    >
      <div className={'terrain-views ' + view}>
        {view !== 'scene' && (
          <RendererBoundary label="2D map">
            <TerrainMap {...props} />
          </RendererBoundary>
        )}
        {view !== 'map' && (
          <RendererBoundary label="3D terrain">
            <Suspense fallback={<div className="loading">Loading 3D terrain…</div>}>
              <TerrainScene {...props} />
            </Suspense>
          </RendererBoundary>
        )}
      </div>
      <div className="map-legend">
        <span>
          <i className="legend-route" />
          Planned route
        </span>
        <span>
          <i className="legend-fence" />
          Geofence
        </span>
        <span>
          <i className="legend-zone" />
          Low-link zone
        </span>
        <span className="map-model">LOCAL RASTER</span>
      </div>
    </Panel>
  )
})
function selectAsset(id: string) {
  useOperator.setState({ selected: id })
}

const AssetRow = memo(function AssetRow({
  a,
  selected,
  hasPose,
  stale,
  onAsset,
}: {
  a: Site['assets'][number]
  selected: boolean
  hasPose: boolean
  stale: boolean
  onAsset: (id: string) => void
}) {
  const air = a.kind.toUpperCase() === 'UAV',
    Icon = air ? Drone : Truck
  return (
    <button
      onClick={() => onAsset(a.id)}
      className={'asset-card ' + (selected ? 'active' : '')}
      aria-pressed={selected}
    >
      <span className={'asset-glyph ' + (air ? 'air' : 'ground')}>
        <Icon size={23} />
      </span>
      <span className="asset-name">
        <strong>{a.name}</strong>
        <small>
          {a.id.toUpperCase()} · {stale ? 'Last known' : air ? 'Aerial' : 'Ground'}
        </small>
      </span>
      <span
        className={'asset-signal ' + (stale ? 'stale' : hasPose ? 'has-data' : '')}
        title={stale ? 'Last known position' : hasPose ? 'Reported pose available' : 'Waiting for pose'}
      >
        <Activity size={17} />
      </span>
    </button>
  )
})
export function AssetPanel({
  site,
  assets,
  selected,
  onAsset,
  capture,
}: {
  capture?: Finding
  site: Site
  assets: Frame['assets']
  selected: string
  onAsset: (id: string) => void
}) {
  const active = assets[selected],
    asset = site.assets.find((a) => a.id === selected)
  return (
    <Panel
      title="Assigned assets"
      kicker={
        <>
          <Radio size={12} /> Fleet telemetry
        </>
      }
      action={<span className="count">{String(site.assets.length).padStart(2, '0')}</span>}
      className="asset-panel"
    >
      <div className="asset-list">
        {site.assets.map((a) => (
          <AssetRow
            key={a.id}
            a={a}
            selected={a.id === selected}
            stale={!!assets[a.id] && lastKnown(assets[a.id])}
            hasPose={!!assets[a.id]}
            onAsset={onAsset}
          />
        ))}
      </div>
      <div className="telemetry-detail">
        <div className="mini-head">
          <span className="overline">{asset?.name} telemetry</span>
          <Quality ageMs={active?.ageMs} source={active?.quality} />
        </div>
        {active && (
          <div className="measurement">
            {active.quality === 'last_known' ? 'GNSS degraded' : active.quality.toUpperCase()} · fix age{' '}
            {(active.ageMs / 1000).toFixed(1)} s {active.inGap ? '· evidence missing' : ''}
          </div>
        )}
        <dl className="telemetry-stats">
          <div>
            <dt>Height AGL</dt>
            <dd>
              {active ? active.agl.toFixed(1) : '—'} <small>m</small>
            </dd>
          </div>
          <div>
            <dt>Battery</dt>
            <dd>
              {active?.battery?.toFixed(0) ?? '—'} <small>%</small>
            </dd>
          </div>
          <div>
            <dt>Uncertainty</dt>
            <dd>
              {active ? active.uncertainty.toFixed(1) : '—'} <small>m</small>
            </dd>
          </div>
        </dl>
        <div className="mini-head">
          <span className="overline">Altitude trace</span>
          <span className="mono tiny">AGL / M</span>
        </div>
        {active && active.series.length > 1 ? (
          <TelemetryChart series={active.series} latest={active.agl} />
        ) : (
          <div className="chart-empty">Awaiting recorded samples</div>
        )}
        {capture && capture.asset_id === selected && (
          <p className="capture-note">
            <ScanLine size={12} /> {capture.title} · T+{timecode(capture.sim_time_ms)}
          </p>
        )}
        {active && (
          <details className="pose-detail">
            <summary>Position details</summary>
            <dl className="data-list">
              <dt>Position source</dt>
              <dd>{active.quality.replace('_', ' ')}</dd>
              <dt>Measurement age</dt>
              <dd>{(active.ageMs / 1000).toFixed(1)} s</dd>
              <dt>Position (lon / lat)</dt>
              <dd>{active.position.map((n) => n.toFixed(5)).join(', ')}</dd>
              <dt>Speed / heading</dt>
              <dd>
                {active.speed.toFixed(1)} m/s · {active.heading.toFixed(0)}°
              </dd>
            </dl>
            <p>Uncertainty is an illustrative scenario radius.</p>
          </details>
        )}
        {active?.backfilled && <Status tone="warn">Backfilled observation</Status>}
      </div>
    </Panel>
  )
}
const Feed = memo(function Feed({
  events,
  onFinding,
  findingId,
}: {
  findingId: string | null
  events: Frame['timeline']
  onFinding: (id: string) => void
}) {
  const [filter, setFilter] = useState('activity')
  const rows = events
    .filter((e) => (filter === 'activity' ? e.type !== 'diagnostic' : filter === 'all' || e.type === filter))
    .slice(0, 12)
  return (
    <Panel
      title="Mission activity"
      kicker={
        <>
          <Activity size={12} /> Event timeline
        </>
      }
      action={
        <select aria-label="Event filter" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="activity">Operator activity</option>
          <option value="all">All events</option>
          <option value="diagnostic">Diagnostics</option>
          <option value="command_lifecycle">Commands</option>
          <option value="observation">Observations</option>
          <option value="gap">Gaps</option>
        </select>
      }
    >
      {rows.length ? (
        <div className="feed">
          {rows.map((e) => (
            <div key={e.id} className={'feed-row ' + e.type + (e.id === findingId ? ' selected' : '')}>
              <span className="feed-icon">
                {e.type === 'observation' ? (
                  <ScanLine size={15} />
                ) : e.type === 'mission_transition' ? (
                  <Flag size={14} />
                ) : (
                  <Activity size={14} />
                )}
              </span>
              <div>
                {e.type === 'observation' ? (
                  <button className="text-button" onClick={() => onFinding(e.id)}>
                    {e.label}
                  </button>
                ) : (
                  <strong>{e.label}</strong>
                )}
                <small>{e.assetId?.toUpperCase() ?? e.type.replaceAll('_', ' ')}</small>
              </div>
              <time>T+{timecode(e.timeMs)}</time>
            </div>
          ))}
        </div>
      ) : (
        <div className="empty compact">
          <Clock3 />
          <div>
            <strong>No recorded events</strong>
            <p>Start a simulation to record mission activity.</p>
          </div>
        </div>
      )}
    </Panel>
  )
})
const Findings = memo(function Findings({
  items,
  onFinding,
  findingId,
}: {
  findingId: string | null
  items: Finding[]
  onFinding: (id: string) => void
}) {
  return (
    <Panel
      title="Inspection findings"
      kicker={
        <>
          <ScanLine size={12} /> Observations
        </>
      }
      action={<span className="count">{String(items.length).padStart(2, '0')}</span>}
    >
      {items.length ? (
        <div className="finding-list">
          {items.map((f) => (
            <button key={f.id} aria-pressed={findingId === f.id} onClick={() => onFinding(f.id)}>
              {f.media.find((m) => m.status === 'ready') ? (
                <img src={f.media.find((m) => m.status === 'ready')!.thumbnail_url} alt="" />
              ) : (
                <span className="finding-glyph">
                  <MapPin size={18} />
                </span>
              )}
              <span>
                <strong>{f.title}</strong>
                <small>
                  {f.asset_id.toUpperCase()} · T+{timecode(f.sim_time_ms)} · {f.status}
                </small>
              </span>
              <ArrowUpRight size={14} />
            </button>
          ))}
        </div>
      ) : (
        <EmptyFindings />
      )}
    </Panel>
  )
})
export function Workspace({
  site,
  mission,
  run,
  frame,
  findings,
  onFinding,
  findingId,
  downloadable = true,
}: {
  site: Site
  mission: Mission
  run?: Run
  frame: Frame
  findings: Finding[]
  onFinding: (id: string) => void
  findingId: string | null
  downloadable?: boolean
}) {
  const selected = useOperator((s) => s.selected)
  const onAsset = selectAsset
  const plan = run?.config ?? mission
  const historical = frame.mode === 'replay'
  const state = historical ? (frame.recordedState ?? 'Ready') : (run?.state ?? 'Setup')
  return (
    <>
      <div className="summary-strip">
        {[
          [Flag, 'Run status', state, sourceName(run)],
          [Route, 'Planned route', distance(plan.length_m), plan.route.length + ' waypoints'],
          [
            Clock3,
            'Mission time',
            timecode(frame.timeMs, true),
            historical ? 'Recorded time' : 'Run-relative',
          ],
          [Compass, 'Terrain model', site.name, site.attribution ? site.version : 'Local synthetic site'],
        ].map(([icon, label, value, caption]) => {
          const Icon = icon as typeof Flag
          return (
            <div className="summary" key={String(label)}>
              <span className="summary-icon">
                <Icon size={16} />
              </span>
              <div>
                <span className="overline">{String(label)}</span>
                <strong>{String(value)}</strong>
                <small>{String(caption)}</small>
              </div>
            </div>
          )
        })}
      </div>
      {site.attribution && (
        <section className="panel-body" aria-label="Inspection briefing">
          <strong>{site.briefing}</strong>
          <p>{site.criteria}</p>
          <small>{site.attribution}</small>
          <details>
            <summary>
              Route and asset roles · seed {site.seed} · {plan.route.length} waypoints
            </summary>
            {site.assets.map((a) => (
              <p key={a.id}>
                {a.name} · {a.role}
              </p>
            ))}
            <ol>
              {plan.route.map(([lon, lat], i) => (
                <li key={i}>
                  {lat.toFixed(6)}° N, {Math.abs(lon).toFixed(6)}° W
                </li>
              ))}
            </ol>
          </details>
        </section>
      )}
      <div className="live-grid">
        <TerrainPanel
          replayMs={historical ? frame.timeMs : undefined}
          key={site.version}
          site={site}
          route={plan.route}
          assets={frame.assets}
          findings={findings}
          selected={selected}
          findingId={findingId}
          onAsset={onAsset}
          onFinding={onFinding}
        />
        <AssetPanel
          capture={findings.find((f) => f.id === findingId)}
          site={site}
          assets={frame.assets}
          selected={selected}
          onAsset={onAsset}
        />
        <Feed findingId={findingId} events={frame.timeline} onFinding={onFinding} />
        <Findings findingId={findingId} items={findings} onFinding={onFinding} />
      </div>
      {run && downloadable && (
        <footer className="workspace-foot">
          <span>Illustrative uncertainty · Scenario-defined connectivity</span>
          <div>
            <ArrowDownToLine size={14} />
            <span>Export</span>
            {['json', 'geojson', 'text'].map((f) => (
              <a
                key={f}
                href={
                  '/api/runs/' +
                  run.id +
                  '/export?format=' +
                  f +
                  (historical && frame.replayRevision !== undefined
                    ? '&revision=' + frame.replayRevision
                    : '')
                }
                download
              >
                {f === 'text' ? 'Summary' : f.toUpperCase()}
              </a>
            ))}
          </div>
        </footer>
      )}
    </>
  )
}
