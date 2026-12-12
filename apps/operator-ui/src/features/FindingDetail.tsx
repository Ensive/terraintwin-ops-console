import { useEffect, useRef } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Check, FileImage, History, MapPin, Upload, X } from 'lucide-react'
import { api } from './api'
import { errorText, timecode, type Finding } from './models'
import { Notice, Status } from '../components/Status'
export default function FindingDetail({
  finding,
  writable,
  reviewable = writable,
  runId,
  onClose,
  onSeek,
}: {
  finding: Finding
  writable: boolean
  reviewable?: boolean
  runId: string
  onClose: () => void
  onSeek: () => void
}) {
  const qc = useQueryClient(),
    dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const d = dialog.current
    if (d && !d.open) d.showModal()
    return () => d?.close()
  }, [])
  const refresh = () => qc.invalidateQueries({ queryKey: ['findings', runId] })
  const review = useMutation({
    mutationFn: () =>
      api('/findings/' + finding.id, 'PATCH', {
        status: finding.status === 'open' ? 'reviewed' : 'open',
      }),
    onSuccess: refresh,
  })
  const upload = useMutation({
    mutationFn: async (file: File) => {
      if (file.size > 5 * 1024 * 1024) throw new Error('Maximum upload size is 5 MiB')
      // The server scopes this key to the finding. Re-selecting identical bytes
      // after a dropped response, even after refresh, addresses the same row.
      const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', await file.arrayBuffer()))
      const body = new FormData()
      body.append('file', file)
      return api('/findings/' + finding.id + '/media', 'POST', body, {
        'Idempotency-Key': Array.from(hash, (byte) => byte.toString(16).padStart(2, '0')).join(''),
      })
    },
    onSuccess: refresh,
  })
  return (
    <dialog aria-labelledby="finding-title" ref={dialog} onCancel={onClose} className="finding-detail">
      <header className="dialog-head">
        <span className="overline">
          <FileImage size={14} /> Inspection detail
        </span>
        <button aria-label="Close finding" onClick={onClose} className="icon-btn">
          <X size={18} />
        </button>
      </header>
      <h2 id="finding-title">{finding.title}</h2>
      <Status tone={finding.status === 'open' ? 'warn' : 'good'}>{finding.status}</Status>
      <div className="media-gallery">
        {finding.media.length === 0 ? (
          <div className="empty">
            <FileImage />
            <b>No attached media</b>
          </div>
        ) : (
          finding.media.map((m) =>
            m.status === 'ready' ? (
              <figure key={m.id}>
                <a href={m.url} target="_blank" rel="noreferrer">
                  <img src={m.thumbnail_url} alt={'Inspection attachment for ' + finding.title} />
                </a>
                <figcaption>{m.provenance ?? 'Inspection attachment'}</figcaption>
              </figure>
            ) : (
              <div key={m.id} className="empty">
                <FileImage />
                Media {m.status}
              </div>
            ),
          )
        )}
      </div>
      <p>{finding.description}</p>
      <dl className="data-list">
        <dt>Reporting asset</dt>
        <dd>{finding.asset_id.toUpperCase()}</dd>
        <dt>Capture time</dt>
        <dd>T+{timecode(finding.sim_time_ms)}</dd>
        {finding.captured_at && (
          <>
            <dt>Source capture (UTC)</dt>
            <dd>{new Date(finding.captured_at).toISOString().replace('T', ' ').slice(0, 19)}</dd>
          </>
        )}
        {finding.source_id && (
          <>
            <dt>Source</dt>
            <dd>{finding.source_id}</dd>
          </>
        )}
        <dt>WGS84 lon / lat</dt>
        <dd>{finding.position.map((v) => v.toFixed(5)).join(', ')}</dd>
        <dt>Provenance</dt>
        <dd>{finding.provenance}</dd>
      </dl>
      <div className="detail-actions">
        <button onClick={onSeek}>
          <History size={15} />
          Replay capture
        </button>
        <button onClick={onClose}>
          <MapPin size={15} />
          View location
        </button>
        <button disabled={!reviewable || review.isPending} onClick={() => review.mutate()}>
          <Check size={15} />
          {finding.status === 'open' ? 'Mark reviewed' : 'Reopen'}
        </button>
      </div>
      {writable && (
        <label className="file-upload">
          <Upload size={15} />
          {upload.isPending ? 'Uploading…' : 'Attach inspection image'}
          <input
            type="file"
            accept="image/png,image/jpeg"
            disabled={upload.isPending}
            onChange={(e) => {
              const f = e.target.files?.[0]
              if (f) upload.mutate(f)
              e.target.value = ''
            }}
          />
        </label>
      )}
      {(review.error || upload.error) && <Notice>{errorText(review.error || upload.error)}</Notice>}
    </dialog>
  )
}
