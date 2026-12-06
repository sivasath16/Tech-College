import { useCallback, useEffect, useState } from 'react'
import api, { errorMessage } from '../../api'
import { fmtDateTime, label } from '../student/format'

const PAGE = 25
const SECURITY = new Set(['LOGIN', 'LOGIN_FAILED', 'ACCOUNT_LOCKED', 'STUDENT_RESUME_VIEWED', 'REPORT_EXPORTED'])

export default function AuditPanel() {
  const [f, setF] = useState({ action: '', entity_type: '', admin_email: '', since: '', until: '' })
  const [actions, setActions] = useState([])
  const [rows, setRows] = useState(null)
  const [page, setPage] = useState(0)
  const [error, setError] = useState('')
  const set = (k) => (e) => { setPage(0); setF({ ...f, [k]: e.target.value }) }

  useEffect(() => { api.get('/admin/audit-logs/actions').then((r) => setActions(r.data)).catch(() => {}) }, [])

  const load = useCallback(async () => {
    const params = Object.fromEntries(Object.entries(f).filter(([, v]) => v !== ''))
    if (params.since) params.since = new Date(params.since).toISOString()
    if (params.until) params.until = new Date(`${params.until}T23:59:59`).toISOString()
    try {
      setError('')
      setRows((await api.get('/admin/audit-logs', { params: { ...params, limit: PAGE, offset: page * PAGE } })).data)
    } catch (e) { setError(errorMessage(e)) }
  }, [f, page])
  useEffect(() => { const t = setTimeout(load, 250); return () => clearTimeout(t) }, [load])

  return (
    <div className="stack">
      <div className="card">
        <h3>Audit trail</h3>
        <p className="muted">Every administrative change, sign-in, report export and personal-data access is recorded here. Entries cannot be edited or deleted.</p>
        <div className="cols">
          <label className="field"><span>Action</span>
            <select value={f.action} onChange={set('action')}><option value="">All actions</option>{actions.map((a) => <option key={a} value={a}>{label(a)}</option>)}</select></label>
          <label className="field"><span>Entity</span><input placeholder="e.g. student, drive" value={f.entity_type} onChange={set('entity_type')} /></label>
          <label className="field"><span>Admin email</span><input value={f.admin_email} onChange={set('admin_email')} /></label>
          <label className="field"><span>From</span><input type="date" value={f.since} onChange={set('since')} /></label>
          <label className="field"><span>To</span><input type="date" value={f.until} onChange={set('until')} /></label>
        </div>
      </div>
      {error && <div className="alert error">{error}</div>}
      {rows && rows.length === 0 && <p className="muted">No entries match these filters.</p>}
      {rows?.length > 0 && (
        <div className="card scroll">
          <table>
            <thead><tr><th>When</th><th>Action</th><th>Entity</th><th>Admin</th><th>IP</th><th>Details</th></tr></thead>
            <tbody>
              {rows.map((l) => (
                <tr key={l.id}>
                  <td className="nowrap">{fmtDateTime(l.created_at)}</td>
                  <td className="nowrap"><span className={`badge ${l.action.includes('FAILED') || l.action.includes('LOCKED') ? 'bad' : SECURITY.has(l.action) ? 'warn' : 'info'}`}>{label(l.action)}</span></td>
                  <td>{l.entity_type}{l.entity_id != null && ` #${l.entity_id}`}</td>
                  <td>{l.admin_email}</td>
                  <td>{l.ip_address || '—'}</td>
                  <td className="muted">{l.details ? Object.entries(l.details).map(([k, v]) => `${k}: ${v ?? '—'}`).join(' · ') : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="row">
        <button className="btn small outline" disabled={page === 0} onClick={() => setPage(page - 1)}>← Newer</button>
        <span className="muted">Page {page + 1}</span>
        <button className="btn small outline" disabled={!rows || rows.length < PAGE} onClick={() => setPage(page + 1)}>Older →</button>
      </div>
    </div>
  )
}
