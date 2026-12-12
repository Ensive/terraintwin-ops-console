import { useState } from 'react'
import { useInfiniteQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Copy, History, MapPinned, Plus } from 'lucide-react'
import { api } from '../features/api'
import { distance, errorText, type Mission, type Run } from '../features/models'
import { navigate } from '../features/operator'
import { templates } from '../features/sites'
import { Panel } from '../components/Panel'
import { Notice } from '../components/Status'

function usePages<T extends { id: string }>(path: string, filters: Record<string, string>) {
  return useInfiniteQuery({
    queryKey: ['missions', 'library', path, filters],
    initialPageParam: '',
    queryFn: ({ pageParam }) => {
      const params = new URLSearchParams({ limit: '20' })
      if (pageParam) params.set('after', pageParam)
      for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value)
      return api<T[]>(path + '?' + params)
    },
    getNextPageParam: (last) => (last.length === 20 ? last.at(-1)?.id : undefined),
  })
}
function StatusFilter({
  label,
  value,
  onChange,
}: {
  label: string
  value: string
  onChange: (status: string) => void
}) {
  return (
    <label className="form-field">
      {label}
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">All statuses</option>
        {['ready', 'running', 'holding', 'returning', 'completed', 'aborted'].map((state) => (
          <option key={state}>{state}</option>
        ))}
      </select>
    </label>
  )
}
function HistoryList({ mission }: { mission: Mission }) {
  const [status, setStatus] = useState('')
  const runs = usePages<Run>('/missions/' + mission.id + '/runs', { status })
  const rows = runs.data?.pages.flat()
  return (
    <Panel title={'Run history · ' + mission.name}>
      <div className="panel-body">
        <StatusFilter label="Run status" value={status} onChange={setStatus} />
        {rows?.map((r) => (
          <div key={r.id} className="run-link">
            <span>
              {r.id.slice(0, 12)} · {r.state} · v{r.config.revision} · {r.config.scenario}
            </span>
            {!['aborted', 'completed'].includes(r.state) && (
              <button
                onClick={() =>
                  navigate({ missionId: mission.id, runId: r.id, page: 'live', findingId: null })
                }
              >
                Open run
              </button>
            )}
            <button
              onClick={() =>
                navigate({ missionId: mission.id, runId: r.id, page: 'replay', findingId: null })
              }
            >
              Replay
            </button>
          </div>
        ))}
        {!rows?.length && <p>{runs.isPending ? 'Loading runs…' : 'No matching runs.'}</p>}
        {runs.hasNextPage && (
          <button onClick={() => runs.fetchNextPage()} disabled={runs.isFetching}>
            Older runs
          </button>
        )}
        {runs.error && <Notice>{errorText(runs.error)}</Notice>}
      </div>
    </Panel>
  )
}

export default function Library({
  writable,
  onSelect,
}: {
  writable: boolean
  onSelect: (m: string) => void
}) {
  const [name, setName] = useState('')
  const [templateIndex, setTemplateIndex] = useState(0)
  const [q, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [site, setSite] = useState('')
  const [history, setHistory] = useState<Mission>()
  const template = templates[templateIndex]
  const qc = useQueryClient()
  const list = usePages<Mission>('/missions', { q: q.trim(), site, status })
  const missions = list.data?.pages.flat()
  const create = useMutation({
    networkMode: 'always',
    mutationFn: (m?: Mission) =>
      api<Mission>('/missions', 'POST', {
        name: m ? m.name.slice(0, 95) + ' copy' : name.trim(),
        route: m?.route,
        scenario: (m ?? template).scenario,
        site_id: (m ?? template).site_id,
        terrain_version: (m ?? template).terrain_version,
      }),
    onSuccess: async (m) => {
      qc.setQueryData(['missions', m.id], m)
      await qc.invalidateQueries({ queryKey: ['missions'] })
      onSelect(m.id)
    },
  })
  return (
    <div className="library-grid">
      <Panel title="Saved missions" kicker="Mission library">
        <div className="panel-body">
          <label className="form-field">
            Search missions
            <input type="search" value={q} maxLength={100} onChange={(e) => setSearch(e.target.value)} />
          </label>
          <div className="library-filters">
            <label className="form-field">
              Site filter
              <select value={site} onChange={(e) => setSite(e.target.value)}>
                <option value="">All sites</option>
                {templates.map((t) => (
                  <option value={t.terrain_version} key={t.terrain_version}>
                    {t.name}
                  </option>
                ))}
              </select>
            </label>
            <StatusFilter label="Latest run status" value={status} onChange={setStatus} />
          </div>
          {list.error && <Notice>{errorText(list.error)}</Notice>}
          {!missions?.length && <p>{list.isPending ? 'Loading missions…' : 'No matching missions.'}</p>}
        </div>
        <div className="mission-list">
          {missions?.map((m) => (
            <div key={m.id}>
              <span className="asset-glyph">
                <MapPinned size={24} />
              </span>
              <button className="mission-link" onClick={() => onSelect(m.id)}>
                <strong>{m.name}</strong>
                <small>
                  Plan v{m.revision} · {m.route.length} waypoints · {distance(m.length_m)} ·{' '}
                  {m.terrain_version}
                </small>
              </button>
              <button
                className="icon-btn"
                disabled={!writable || create.isPending}
                aria-label={'Duplicate ' + m.name}
                title="Duplicate"
                onClick={() => create.mutate(m)}
              >
                <Copy size={15} />
              </button>
              <button
                className="icon-btn"
                aria-label={'Run history for ' + m.name}
                title="Run history"
                onClick={() => setHistory(m)}
              >
                <History size={16} />
              </button>
            </div>
          ))}
        </div>
        {list.hasNextPage && (
          <button onClick={() => list.fetchNextPage()} disabled={list.isFetching}>
            More missions
          </button>
        )}
      </Panel>
      <div>
        {history && <HistoryList key={history.id} mission={history} />}
        <Panel title="Create mission">
          <form
            className="panel-body"
            onSubmit={(e) => {
              e.preventDefault()
              if (writable && !create.isPending && name.trim()) create.mutate(undefined)
            }}
          >
            <label className="form-field">
              Mission name
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                maxLength={100}
                placeholder="e.g. East approach inspection"
                required
              />
            </label>
            <label className="form-field">
              Terrain site
              <select value={templateIndex} onChange={(e) => setTemplateIndex(Number(e.target.value))}>
                {templates.map((t, i) => (
                  <option value={i} key={t.terrain_version}>
                    {t.name}
                  </option>
                ))}
              </select>
            </label>
            <p>{template.briefing}</p>
            <p>
              {template.terrain_version} · {template.scenario} · Change scenario in the route planner.
            </p>
            <button className="primary" disabled={!name.trim() || !writable || create.isPending}>
              <Plus size={15} />
              Create mission
            </button>
          </form>
          {create.error && <Notice>{errorText(create.error)}</Notice>}
        </Panel>
      </div>
    </div>
  )
}
