import { useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Activity,
  Box,
  ChevronDown,
  ChevronRight,
  CircleUserRound,
  FolderClosed,
  History,
  LayoutDashboard,
  MapPinned,
  Menu,
  PanelLeftClose,
  PencilRuler,
  Play,
  Route,
  X,
} from 'lucide-react'
import { TeamProfile, TeamSignIn } from './features/TeamSession'
import { api, TeamSignInRequired, establishSession, type Session } from './features/api'
import { errorText, sourceName, type Finding, type Mission, type Run } from './features/models'
import { navigate, useOperator, type Page } from './features/operator'
import { loadReplay, pauseReplay, returnLive, setReplay, useTelemetry } from './data/telemetry'
import { HistoricalBanner, Notice, StreamStatus } from './components/Status'
import { Workspace } from './views/Workspace'
import { loadSite } from './features/sites'
import Library from './views/Library'
import PlanEditor from './features/PlanEditor'
import { Decisions } from './features/Decisions'
import { deviceLink } from './features/contact'
import { CommandBar, ControlRecord } from './features/CommandBar'
import { Playback } from './features/Playback'
import { DiagnosticsView } from './features/Diagnostics'
import FindingDetail from './features/FindingDetail'
import TerrainMap from './views/TerrainMap'
const tabs = [
  ['live', 'Mission overview', LayoutDashboard],
  ['plan', 'Route planner', Route],
  ['replay', 'Mission replay', History],
  ['diagnostics', 'Diagnostics', Activity],
  ['library', 'Mission library', FolderClosed],
] as const
const titles: Record<Page, string> = {
  live: 'Mission overview',
  plan: 'Route planner',
  replay: 'Mission replay',
  diagnostics: 'Diagnostics',
  library: 'Mission library',
}
function Brand() {
  return (
    <div className="brand">
      <div className="brand-mark" aria-hidden>
        <svg viewBox="0 0 42 39" fill="none" stroke="currentColor" strokeWidth="2.1" strokeLinejoin="round">
          <path d="M2 32 17 6l6 10 4-6 13 22H2Z" />
          <path d="m8 32 10-17 5 9 4-7 9 15M14 32l4-7 4 7m3 0 3-5 3 5" />
        </svg>
      </div>
      <div>
        <strong>TerrainTwin</strong>
        <small>OPS CONSOLE</small>
      </div>
    </div>
  )
}
export default function App() {
  const missionId = useOperator((state) => state.missionId)
  const page = useOperator((state) => state.page)
  const findingId = useOperator((state) => state.findingId)
  const runOverride = useOperator((state) => state.runId)
  const qc = useQueryClient()
  const [navOpen, setNavOpen] = useState(false),
    [profile, setProfile] = useState(false),
    [sideCompact, setSideCompact] = useState(false)
  const [narrow, setNarrow] = useState(() => matchMedia('(max-width:960px)').matches)
  const menuButton = useRef<HTMLButtonElement>(null)
  const navClose = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    const mq = matchMedia('(max-width:960px)')
    const update = () => {
      setNarrow(mq.matches)
      if (!mq.matches) setNavOpen(false)
    }
    mq.addEventListener('change', update)
    return () => mq.removeEventListener('change', update)
  }, [])
  useEffect(() => {
    if (!navOpen) return
    navClose.current?.focus()
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setNavOpen(false)
    }
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('keydown', escape)
      menuButton.current?.focus()
    }
  }, [navOpen])
  const [replayError, setReplayError] = useState(''),
    [highlight, setHighlight] = useState<string | null>(null)
  const pendingSeek = useRef<number | null>(null)
  const session = useQuery({
    queryKey: ['session'],
    queryFn: establishSession,
    staleTime: Infinity,
    retry: false,
  })
  const missionsQ = useQuery({
    queryKey: ['missions', missionId],
    queryFn: async () =>
      missionId
        ? api<Mission>('/missions/' + encodeURIComponent(missionId))
        : ((await api<Mission[]>('/missions?limit=1'))[0] ?? null),
    enabled: session.isSuccess,
    refetchInterval: page === 'plan' ? 5000 : false,
  })
  const mission = missionsQ.data
  useEffect(() => {
    if (mission && !missionId) {
      qc.setQueryData(['missions', mission.id], mission)
      navigate({ missionId: mission.id }, true)
    }
    if (!missionId && missionsQ.isSuccess && !mission) navigate({ page: 'library' }, true)
  }, [mission, missionId, missionsQ.isSuccess, qc])
  useEffect(() => {
    setHighlight(null)
  }, [missionId, runOverride])
  const runs = useQuery({
    queryKey: ['runs', mission?.id, 'recent'],
    queryFn: () => api<Run[]>('/missions/' + encodeURIComponent(mission!.id) + '/runs?limit=20'),
    enabled: !!mission && (!runOverride || page === 'replay'),
    refetchInterval: !runOverride ? 1500 : false,
  })
  const bookmark = useQuery({
    queryKey: ['runs', mission?.id, 'bookmark', runOverride],
    enabled: !!mission && !!runOverride,
    queryFn: async () => {
      const record = await api<Run>('/runs/' + encodeURIComponent(runOverride!))
      if (record.mission_id !== mission!.id) throw new Error('Run unavailable for this mission')
      return record
    },
    placeholderData: () => runs.data?.find((r) => r.id === runOverride),
    refetchInterval: page === 'replay' ? false : 1500,
  })
  const run = runOverride ? bookmark.data : runs.data?.[0]
  const [unvalidated, setUnvalidated] = useState(false)
  const shownPlan = page === 'plan' ? mission : (run?.config ?? mission)
  const siteId = shownPlan?.site_id ?? 'riverside-bridge'
  const terrainVersion = shownPlan?.terrain_version ?? 'riverside-v1'
  const siteQ = useQuery({
    queryKey: ['site', siteId, terrainVersion, shownPlan?.site_hashes],
    queryFn: () => loadSite(siteId, terrainVersion, shownPlan?.site_hashes),
    staleTime: Infinity,
    retry: false,
  })
  const external = run?.config.source_mode === 'ros2' || run?.config.source_mode === 'gazebo'
  const finishCapture = useMutation({
    mutationFn: () => api<Run>('/runs/' + run!.id + '/finish-capture', 'POST', {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['runs', mission?.id] }),
  })
  const teamSession = session.data?.deployment === 'team'
  const frame = useTelemetry(run?.id ?? null, undefined, !teamSession)
  const findingsQ = useQuery({
    queryKey: ['findings', run?.id],
    queryFn: () => api<Finding[]>('/runs/' + run!.id + '/findings'),
    enabled: !!run,
    refetchInterval: 1800,
  })
  const findings = findingsQ.data ?? [],
    requestedFinding = findings.find((f) => f.id === findingId),
    detail =
      requestedFinding &&
      (page !== 'replay' ||
        (frame.mode === 'replay' && frame.replayFindingIds?.includes(requestedFinding.id)))
        ? requestedFinding
        : undefined
  useEffect(() => {
    document.title = (mission?.name ?? 'Riverside Bridge') + ' · ' + titles[page] + ' | TerrainTwin'
  }, [mission?.name, page])
  const go = useCallback(
    (p: Page) => {
      setNavOpen(false)
      setProfile(false)
      navigate({
        page: p,
        findingId: null,
        runId: run?.id ?? null,
      })
    },
    [run?.id],
  )
  const selectFinding = useCallback(
    (id: string) => {
      setHighlight(id)
      navigate({ findingId: id, runId: run?.id ?? null })
    },
    [run?.id],
  )
  useEffect(() => {
    if (detail) {
      if (page === 'replay') {
        pauseReplay()
        setReplay(detail.sim_time_ms)
      }
      useOperator.setState({ selected: detail.asset_id })
      setHighlight(detail.id)
    }
  }, [detail?.id, page])
  const previousPage = useRef(page)
  useEffect(() => {
    if (previousPage.current === 'replay' && page !== 'replay') {
      pendingSeek.current = null
      returnLive()
    }
    previousPage.current = page
  }, [page])
  const [replayAttempt, retryReplay] = useState(0)
  useEffect(() => {
    if (page !== 'replay' || !run?.id) return
    let current = true
    setReplayError('')
    loadReplay(run.id)
      .then(() => {
        if (current && pendingSeek.current !== null) {
          setReplay(pendingSeek.current)
          pendingSeek.current = null
        }
      })
      .catch((e) => {
        if (current) setReplayError(errorText(e))
      })
    return () => {
      current = false
    }
  }, [page, run?.id, replayAttempt])
  const onRun = async (r: Run) => {
    await qc.invalidateQueries({ queryKey: ['runs', mission?.id] })
    await qc.invalidateQueries({ queryKey: ['missions'] })
    qc.setQueryData(['runs', r.mission_id, 'bookmark', r.id], r)
    navigate({ missionId: r.mission_id, page: 'live', runId: r.id, findingId: null }, true)
  }
  const newRun = useMutation({
    networkMode: 'always',
    mutationFn: () =>
      api<Run>('/missions/' + mission!.id + '/runs', 'POST', { expected_revision: mission!.revision }),
    onSuccess: onRun,
    onError: () => qc.invalidateQueries({ queryKey: ['missions'] }),
  })
  const changeRole = useMutation({
    mutationFn: (role: string) => api<Session>('/session', 'POST', { role }),
    onSuccess: (s) => {
      qc.setQueryData(['session'], s)
      setProfile(false)
      window.location.reload()
    },
  })
  const [serverMode, setServerMode] = useState<{ mode: 'live' | 'replay'; epoch: number } | null>(null)
  const [modeAttempt, retryMode] = useState(0)
  const [modeError, setModeError] = useState('')
  const modeQueue = useRef(Promise.resolve())
  useEffect(() => {
    if (!session.isSuccess) return
    let current = true
    const mode = page === 'replay' ? 'replay' : 'live'
    setServerMode(null)
    modeQueue.current = modeQueue.current.then(async () => {
      if (!current) return
      try {
        const response = await api<{ mode: 'live' | 'replay'; epoch: number }>('/session/mode', 'POST', {
          mode,
        })
        if (current) {
          setServerMode(response)
          setModeError('')
        }
      } catch (e) {
        if (current) setModeError(errorText(e))
      }
    })
    return () => {
      current = false
    }
  }, [page === 'replay', session.isSuccess, session.data?.role, modeAttempt])
  const writable =
    serverMode?.mode === 'live' &&
    session.data?.role === 'operator' &&
    page !== 'replay' &&
    frame.mode !== 'replay'
  const publicSession = session.data?.deployment === 'public'
  const canChangeRole = session.data?.deployment === 'local'
  const selectMission = (id: string) => {
    navigate({ missionId: id, page: 'live', findingId: null, runId: null })
    setNavOpen(false)
  }
  if (session.error instanceof TeamSignInRequired) return <TeamSignIn />
  const error = session.error || missionsQ.error || siteQ.error || bookmark.error || runs.error
  return (
    <div className={'shell ' + (sideCompact ? 'compact-nav ' : '') + (navOpen ? 'nav-open' : '')}>
      <a className="skip" href="#workspace">
        Skip to workspace
      </a>
      {navOpen && (
        <button className="scrim" onClick={() => setNavOpen(false)} aria-label="Close navigation" />
      )}
      <aside className="sidebar" inert={narrow && !navOpen}>
        <Brand />
        <button
          ref={navClose}
          className="mobile-close icon-btn"
          aria-label="Close menu"
          onClick={() => setNavOpen(false)}
        >
          <X size={18} />
        </button>
        <div className="nav-section-title">WORKSPACE</div>
        <nav aria-label="Main navigation">
          {tabs.slice(0, 4).map(([v, label, Icon]) => (
            <button
              key={v}
              title={label}
              aria-current={page === v ? 'page' : undefined}
              onClick={() => go(v)}
            >
              <Icon size={17} />
              <span>{label}</span>
              {page === v && <i />}
            </button>
          ))}
        </nav>
        <div className="nav-section-title second">MANAGEMENT</div>
        <nav>
          <button
            title="Mission library"
            aria-current={page === 'library' ? 'page' : undefined}
            onClick={() => go('library')}
          >
            <FolderClosed size={17} />
            <span>Mission library</span>
            {page === 'library' && <i />}
          </button>
        </nav>
        <div className="nav-bottom">
          <div className="environment">
            <span className="environment-icon">
              <Box size={17} />
            </span>
            <span>
              <b>{teamSession ? 'Team simulator' : publicSession ? 'Hosted simulator' : 'Local simulator'}</b>
              <small>{sourceName(run)}</small>
            </span>
          </div>
          <div className="profile-wrap">
            {profile && canChangeRole && (
              <div className="profile-menu">
                <b>Demo identity</b>
                {['viewer', 'operator'].map((r) => (
                  <button
                    disabled={r === session.data?.role || changeRole.isPending}
                    key={r}
                    onClick={() => changeRole.mutate(r)}
                  >
                    Switch to {r}
                  </button>
                ))}
                {changeRole.error && <Notice>{errorText(changeRole.error)}</Notice>}
              </div>
            )}
            {teamSession && session.data ? (
              <TeamProfile session={session.data} />
            ) : canChangeRole ? (
              <button className="profile" onClick={() => setProfile(!profile)} aria-expanded={profile}>
                <span className="avatar">
                  <CircleUserRound size={20} />
                </span>
                <span>
                  <b>Local {session.data?.role ?? 'session'}</b>
                  <small>Riverside workspace</small>
                </span>
                <ChevronDown size={14} />
              </button>
            ) : (
              <div className="profile">
                <span className="avatar">
                  <CircleUserRound size={20} />
                </span>
                <span>
                  <b>{publicSession ? 'Demo operator' : 'Demo session'}</b>
                  <small>{publicSession ? 'Your private workspace' : 'Connecting to workspace'}</small>
                </span>
              </div>
            )}
          </div>
        </div>
      </aside>
      <main id="workspace" tabIndex={-1} inert={narrow && navOpen}>
        <header className="topbar">
          <div className="breadcrumbs">
            <button
              ref={menuButton}
              className="mobile-menu icon-btn"
              aria-label="Open navigation"
              onClick={() => setNavOpen(true)}
            >
              <Menu size={19} />
            </button>
            <button
              className="collapse icon-btn"
              aria-label="Toggle sidebar"
              onClick={() => setSideCompact(!sideCompact)}
            >
              <PanelLeftClose size={16} />
            </button>
            <span>Workspace</span>
            <ChevronRight size={12} />
            <b>{titles[page]}</b>
          </div>
          <div className="top-meta">
            {run ? (
              <StreamStatus status={frame.stream} />
            ) : (
              <span className="stream-status">Session {session.isError ? 'offline' : 'initializing'}</span>
            )}
            <span className="simulation-tag">
              <Box size={12} />
              {external ? sourceName(run) : 'Simulation'}
            </span>
          </div>
        </header>
        <div className="content">
          <div className="heading">
            <div>
              <div className="overline mission-eyebrow">
                <MapPinned size={13} />
                {page === 'library' ? 'Workspace / Missions' : 'Infrastructure inspection'}
                {mission && <span className="revision">REV {String(mission.revision).padStart(2, '0')}</span>}
              </div>
              <h1>
                {page === 'live' || page === 'replay'
                  ? (mission?.name ?? siteQ.data?.name ?? 'Riverside Bridge')
                  : titles[page]}
              </h1>
              <p>
                {page === 'live'
                  ? 'Post-storm bridge and access road survey.'
                  : page === 'plan'
                    ? 'Edit the inspection route and validate the next plan revision.'
                    : page === 'diagnostics'
                      ? 'Monitor delivery, source quality, and simulator recovery.'
                      : page === 'library'
                        ? 'Create, duplicate, and open saved inspection missions.'
                        : 'Review recorded positions, findings, and quality changes.'}
              </p>
            </div>
            {mission && (
              <div className="heading-actions">
                {page === 'live' && (
                  <>
                    <button onClick={() => go('plan')}>
                      <PencilRuler size={15} />
                      Edit plan
                    </button>
                    {external && run?.state === 'running' && (
                      <button
                        disabled={!writable || finishCapture.isPending}
                        onClick={() => finishCapture.mutate()}
                      >
                        {finishCapture.isPending ? 'Finishing capture…' : 'Finish capture'}
                      </button>
                    )}
                    {(runOverride ? bookmark.isSuccess : runs.isSuccess) && !external && !!siteQ.data && (
                      <CommandBar
                        sessionEpoch={serverMode?.epoch ?? 0}
                        key={run?.id ?? mission.id}
                        run={run}
                        mission={mission.id}
                        revision={mission.revision}
                        actor={session.data?.actor}
                        writable={writable}
                        onNew={onRun}
                      />
                    )}
                  </>
                )}
                {page === 'plan' && (
                  <button
                    className="primary"
                    disabled={!writable || newRun.isPending || !siteQ.data || unvalidated}
                    onClick={() => newRun.mutate()}
                  >
                    <Play size={14} />
                    Create run from plan
                  </button>
                )}
              </div>
            )}
          </div>
          {session.data?.role === 'viewer' && (
            <div className="feedback">Viewer session · Read-only workspace</div>
          )}
          {external && page === 'live' && (
            <div className="feedback">
              Recording source · {sourceName(run)} · The route is an inspection reference for this capture.
            </div>
          )}
          {finishCapture.error && <Notice>{errorText(finishCapture.error)}</Notice>}
          {modeError && (
            <Notice>
              Session mode could not be confirmed. {modeError}{' '}
              <button onClick={() => retryMode((n) => n + 1)}>Retry session mode</button>
            </Notice>
          )}
          {(error || newRun.error) && (
            <Notice>
              {errorText(error || newRun.error)}{' '}
              <button onClick={() => qc.invalidateQueries()}>Retry connection</button>
            </Notice>
          )}
          {page === 'live' && run && mission && run.config.revision !== mission.revision && (
            <div className="feedback">
              This run uses plan v{run.config.revision}. Saved plan v{mission.revision} is available.{' '}
              <button disabled={!writable || newRun.isPending || !siteQ.data} onClick={() => newRun.mutate()}>
                Create updated run
              </button>
            </div>
          )}
          {frame.error && <Notice>{frame.error}</Notice>}
          {mission && run && (page === 'live' || page === 'plan') && (
            <section aria-label="Run comparison" className="run-comparison">
              <strong>
                Run {run.id.slice(0, 12)} · {run.state}
              </strong>
              <span>
                Frozen v{run.config.revision} · {run.config.route.length} waypoints ·{' '}
                {run.config.terrain_version} · {run.config.scenario}
              </span>
              <span>
                Saved v{mission.revision} · {mission.route.length} waypoints · {mission.terrain_version} ·{' '}
                {mission.scenario}
              </span>
              {!external && (
                <span>
                  Device link · {deviceLink(run.last_report_at)} · Last contact{' '}
                  {run.last_report_at ? new Date(run.last_report_at).toLocaleTimeString() : 'unknown'}
                </span>
              )}
              {!external && <ControlRecord run={run} />}
            </section>
          )}
          {page === 'live' && mission?.warnings?.map((w) => <Notice key={w}>{w}</Notice>)}
          {page === 'library' && session.isSuccess ? (
            <Library writable={writable} onSelect={selectMission} />
          ) : mission && siteQ.data ? (
            <>
              {page === 'plan' && (
                <PlanEditor
                  onBlocked={setUnvalidated}
                  key={mission.id}
                  mission={mission}
                  site={siteQ.data}
                  writable={writable}
                />
              )}
              {page === 'replay' && (
                <>
                  <HistoricalBanner onLive={() => go('live')} />
                  {run && frame.mode === 'replay' ? (
                    <Playback
                      frame={frame}
                      findings={findings.filter((f) => frame.replayFindingIds?.includes(f.id))}
                      runs={runs.data?.some((r) => r.id === run.id) ? runs.data : [run, ...(runs.data ?? [])]}
                      runId={run.id}
                      onRun={(id) => navigate({ runId: id, findingId: null })}
                    />
                  ) : (
                    <div className="feedback">
                      {replayError ||
                        (!run ? 'Create a run to record a mission.' : 'Loading recorded history…')}
                      {replayError && <button onClick={() => retryReplay((n) => n + 1)}>Retry replay</button>}
                    </div>
                  )}
                </>
              )}
              {(page === 'live' || (page === 'replay' && frame.mode === 'replay')) && (
                <Workspace
                  site={siteQ.data}
                  mission={mission}
                  run={run}
                  frame={frame}
                  findings={
                    page === 'replay'
                      ? findings.filter(
                          (f) => frame.replayFindingIds?.includes(f.id) && f.sim_time_ms <= frame.timeMs,
                        )
                      : findings
                  }
                  onFinding={selectFinding}
                  findingId={highlight ?? findingId}
                />
              )}
              {run && (page === 'live' || (page === 'replay' && frame.mode === 'replay')) && (
                <Decisions
                  key={run.id}
                  run={run}
                  frame={frame}
                  writable={writable}
                  actor={session.data?.actor}
                  sessionEpoch={serverMode?.epoch ?? 0}
                  onFinding={selectFinding}
                />
              )}
              {page === 'diagnostics' &&
                (run ? (
                  <DiagnosticsView run={run} frame={frame} writable={writable} />
                ) : (
                  <p className="empty">Create a run to inspect its diagnostics.</p>
                ))}
              {findingId &&
                detail &&
                run &&
                (page !== 'replay' || (!frame.playing && frame.timeMs === detail.sim_time_ms)) && (
                  <FindingDetail
                    reviewable={
                      teamSession
                        ? session.data?.role === 'reviewer' &&
                          serverMode?.mode === 'live' &&
                          page !== 'replay' &&
                          frame.mode !== 'replay'
                        : writable
                    }
                    key={detail.id}
                    finding={detail}
                    runId={run.id}
                    writable={writable}
                    onClose={() => navigate({ findingId: null })}
                    onSeek={() => {
                      if (page === 'replay') setReplay(detail.sim_time_ms)
                      else pendingSeek.current = detail.sim_time_ms
                      navigate({ page: 'replay', findingId: null })
                    }}
                  />
                )}
              {findingId &&
                findingsQ.isSuccess &&
                (page !== 'replay' || frame.mode === 'replay') &&
                !detail && (
                  <Notice>
                    This finding is unavailable in the selected recording revision.{' '}
                    <button onClick={() => navigate({ findingId: null })}>Dismiss</button>
                  </Notice>
                )}
            </>
          ) : siteQ.data && error ? (
            <div className="panel">
              <div className="panel-title">
                <h2>Local terrain preview</h2>
                <span className="overline">Fixture route</span>
              </div>
              <TerrainMap
                site={siteQ.data}
                route={siteQ.data.route}
                assets={{}}
                findings={[]}
                selected=""
                findingId={null}
                onAsset={() => {}}
                onFinding={() => {}}
              />
            </div>
          ) : (
            <div className="loading">
              {siteQ.error
                ? 'Terrain unavailable'
                : mission
                  ? 'Loading site…'
                  : missionsQ.isSuccess
                    ? 'Mission unavailable in this workspace'
                    : 'Loading workspace…'}
            </div>
          )}
        </div>
      </main>
    </div>
  )
}
