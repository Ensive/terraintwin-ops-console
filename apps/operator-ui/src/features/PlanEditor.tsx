import { useEffect, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Plus, Save, Trash2 } from 'lucide-react'
import { api } from './api'
import { distance, errorText, type Mission, type Point, type Site } from './models'
import { toGeo, toLocal } from '../geo'
import TerrainMap from '../views/TerrainMap'
import { Panel, RendererBoundary } from '../components/Panel'
import { Notice, Status } from '../components/Status'
export default function PlanEditor({
  onBlocked,
  mission,
  site,
  writable,
}: {
  onBlocked: (blocked: boolean) => void
  mission: Mission
  site: Site
  writable: boolean
}) {
  const [route, setRoute] = useState<Point[]>(mission.route),
    [scenario, setScenario] = useState(mission.scenario)
  const [message, setMessage] = useState('')
  const [baseRevision, setBaseRevision] = useState(mission.revision)
  const qc = useQueryClient()
  function update(i: number, point: Point) {
    setMessage('')
    setRoute((old) => old.map((p, j) => (j === i ? point : p)))
  }
  const persist = useMutation({
    networkMode: 'always',
    onError: () => qc.invalidateQueries({ queryKey: ['missions'] }),
    mutationFn: () =>
      api<Mission>('/missions/' + mission.id + '/plan', 'PUT', {
        expected_revision: baseRevision,
        route,
        scenario,
      }),
    onSuccess: async (saved) => {
      setRoute(saved.route)
      setBaseRevision(saved.revision)
      setMessage('Saved plan revision ' + saved.revision + '. Create a new run to use it.')
      await qc.invalidateQueries({ queryKey: ['missions'] })
    },
  })
  const changed = scenario !== mission.scenario || JSON.stringify(route) !== JSON.stringify(mission.route)
  const blocked = changed || baseRevision !== mission.revision || persist.isPending
  useEffect(() => onBlocked(blocked), [blocked, onBlocked])
  const length = route.reduce((sum, p, i) => (i === 0 ? 0 : sum + Math.hypot(...toLocal(p, route[i - 1]))), 0)
  return (
    <div className="plan-grid">
      <Panel
        title="Route editor"
        kicker="Mission setup"
        action={<Status tone="blue">Plan v{baseRevision}</Status>}
      >
        <RendererBoundary label="2D map">
          <TerrainMap
            site={site}
            route={route}
            assets={{}}
            findings={[]}
            selected=""
            findingId={null}
            onAsset={() => {}}
            onFinding={() => {}}
            edit={writable ? update : undefined}
          />
        </RendererBoundary>
        <div className="panel-foot">
          {route.length} waypoints <span>{distance(length)} planned</span>
        </div>
      </Panel>
      <Panel
        title="Waypoints"
        action={
          <button
            className="icon-btn"
            disabled={!writable || route.length >= 64}
            aria-label="Add waypoint"
            onClick={() => {
              const [e, n] = toLocal(route.at(-1)!, site.origin)
              setRoute([...route, toGeo(e + 10, n, site.origin)])
            }}
          >
            <Plus size={16} />
          </button>
        }
      >
        <div className="panel-body">
          <p className="muted">
            Drag a marker or edit offsets in metres from the site origin. The geofence includes its boundary.
          </p>
          <div className="waypoint-list">
            {route.map((p, i) => {
              const [e, n] = toLocal(p, site.origin)
              return (
                <div className="waypoint-row" key={i}>
                  <b>{String(i + 1).padStart(2, '0')}</b>
                  {[e, n].map((v, axis) => (
                    <label key={axis}>
                      {axis === 0 ? 'East' : 'North'}
                      <input
                        type="number"
                        step="1"
                        disabled={!writable}
                        aria-label={'Waypoint ' + (i + 1) + (axis === 0 ? ' east' : ' north')}
                        value={Math.round(v)}
                        onChange={(ev) => {
                          const val = ev.target.valueAsNumber
                          if (Number.isFinite(val))
                            update(i, toGeo(axis === 0 ? val : e, axis === 1 ? val : n, site.origin))
                        }}
                      />
                    </label>
                  ))}
                  <button
                    className="icon-btn"
                    aria-label={'Remove waypoint ' + (i + 1)}
                    disabled={!writable || route.length <= 2}
                    onClick={() => setRoute(route.filter((_, idx) => idx !== i))}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              )
            })}
          </div>
          <label className="form-field">
            Simulation scenario
            <select disabled={!writable} value={scenario} onChange={(e) => setScenario(e.target.value)}>
              {Array.from(
                new Set([
                  mission.scenario,
                  'nominal',
                  'gnss_degradation',
                  'link_loss',
                  'recovery',
                  'restart',
                  'overflow',
                ]),
              ).map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          {changed && (
            <Notice>
              Proposed v{baseRevision + 1} · {route.length} waypoints · {distance(length)} · {scenario}.
              Validate and save to enable launch. Existing runs keep their original plan.
            </Notice>
          )}
          {mission.warnings?.map((w) => (
            <Notice key={w}>Saved plan · {w}</Notice>
          ))}
          {baseRevision !== mission.revision && (
            <Notice>
              Another revision is available.{' '}
              <button
                onClick={() => {
                  setRoute(mission.route)
                  setScenario(mission.scenario)
                  setBaseRevision(mission.revision)
                }}
              >
                Load saved revision
              </button>
            </Notice>
          )}
          {persist.error && <Notice>{errorText(persist.error)}</Notice>}
          {message && <p role="status">{message}</p>}
          <button
            className="primary full"
            disabled={!writable || persist.isPending || baseRevision !== mission.revision}
            onClick={() => persist.mutate()}
          >
            <Save size={15} />
            {persist.isPending ? 'Validating…' : 'Validate & save revision'}
          </button>
        </div>
      </Panel>
    </div>
  )
}
