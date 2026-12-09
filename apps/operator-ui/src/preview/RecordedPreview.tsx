import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { History } from 'lucide-react'
import { Notice } from '../components/Status'
import { pauseReplay, setReplay, useTelemetry } from '../data/telemetry'
import { localData } from '../features/api'
import FindingDetail from '../features/FindingDetail'
import { errorText, type Site } from '../features/models'
import { navigate, useOperator } from '../features/operator'
import { Playback } from '../features/Playback'
import { Workspace } from '../views/Workspace'
import { manifest } from './manifest'
import recordingUrl from './recording.json?url'

// The manifest belongs to the bundled recording. The worker validates all 600 events at entry.
const { run, findings } = manifest
const runs = [run]
const firstFinding = findings[0]

export default function RecordedPreview() {
  const findingId = useOperator((state) => state.findingId)
  const [recording] = useState(() => ({
    url: recordingUrl,
    revision: run.cursor,
    startMs: (findings.find((f) => f.id === findingId) ?? firstFinding).sim_time_ms,
  }))
  const frame = useTelemetry(run.id, recording)
  const site = useQuery({
    queryKey: ['site'],
    queryFn: () => localData<Site>('site.json'),
    staleTime: Infinity,
  })
  const visible = findings.filter(
    (f) => frame.replayFindingIds?.includes(f.id) && f.sim_time_ms <= frame.timeMs,
  )
  const detail = visible.find((f) => f.id === findingId)
  useEffect(() => {
    document.title = 'Riverside Bridge · Recorded mission | TerrainTwin'
  }, [])
  useEffect(() => {
    if (detail) useOperator.setState({ selected: detail.asset_id })
  }, [detail])
  function choose(id: string | null) {
    pauseReplay()
    navigate({ missionId: run.mission_id, runId: run.id, page: 'replay', findingId: id })
  }
  return (
    <main className="content recorded-preview">
      <header className="heading">
        <div>
          <span className="overline mission-eyebrow">TerrainTwin Ops Console</span>
          <h1>Riverside Bridge</h1>
          <p>
            Inspect a recorded UAV and UGV survey of the bridge and its west approach after a fictional storm.
          </p>
        </div>
      </header>
      <div className="historical">
        <History size={17} aria-hidden />
        <span>
          <b>Read-only mission replay</b> · Recorded on the local deterministic simulator
        </span>
      </div>
      {frame.error || site.error ? (
        <Notice>
          {frame.error || errorText(site.error)}{' '}
          <button onClick={() => location.reload()}>Reload recording</button>
        </Notice>
      ) : frame.mode !== 'replay' || !site.data ? (
        <p role="status">Loading the recorded mission…</p>
      ) : (
        <>
          <Playback frame={frame} findings={findings} runs={runs} runId={run.id} />
          <Workspace
            site={site.data}
            mission={run.config}
            run={run}
            frame={frame}
            findings={visible}
            findingId={findingId}
            onFinding={choose}
            downloadable={false}
          />
          <p className="preview-source">
            Recorded edge overflow left a gap from 12.25 to 18.60 seconds. Inspection images and position
            uncertainty are synthetic.
          </p>
          {detail && (
            <FindingDetail
              finding={detail}
              runId={run.id}
              writable={false}
              onClose={() => choose(null)}
              onSeek={() => {
                setReplay(detail.sim_time_ms)
                choose(null)
              }}
            />
          )}
        </>
      )}
    </main>
  )
}
