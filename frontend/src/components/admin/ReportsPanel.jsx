import { useCallback, useEffect, useState } from 'react'
import api, { errorMessage } from '../../api'
import { downloadFile, fmtDateTime, label } from '../student/format'

const TABS = [
  ['overview', 'Placement statistics'], ['departments', 'Departments'], ['companies', 'Companies'],
  ['drives', 'Drive participation'], ['applications', 'Applications by job'], ['analytics', 'Analytics outputs'],
]

function Bars({ rows, value, text, max, good }) {
  const top = max ?? Math.max(1, ...rows.map(value))
  return (
    <div className="bars">
      {rows.map((r, i) => (
        <div className="barrow" key={i}>
          <span>{text(r)}</span>
          <span className="track"><span className={`fill ${good ? 'good' : ''}`} style={{ width: `${Math.min(100, (100 * value(r)) / top)}%` }} /></span>
          <b>{value(r)}{max === 100 ? '%' : ''}</b>
        </div>
      ))}
    </div>
  )
}

const Stat = ({ name, value, tone }) => <div className="card stat"><span className="muted">{name}</span><b className={tone}>{value}</b></div>

function Overview({ s }) {
  const stages = Object.entries(s.applications_by_status)
  return (
    <>
      <div className="grid3">
        <Stat name="Students" value={s.students} />
        <Stat name="Placed" value={s.placed} tone="good" />
        <Stat name="Placement %" value={`${s.placement_percent}%`} tone="good" />
        <Stat name="Applications" value={s.applications} />
        <Stat name="Selection rate" value={`${s.selection_rate}%`} />
        <Stat name="Offer acceptance" value={`${s.offer_acceptance_rate}%`} />
      </div>
      <div className="card"><h3>Applications by stage</h3><Bars rows={stages} value={([, n]) => n} text={([k]) => label(k)} /></div>
      <div className="card"><h3>Offer letters</h3><Bars rows={Object.entries(s.offers_by_status)} value={([, n]) => n} text={([k]) => label(k)} good /></div>
      <p className="muted">{s.students_applied} of {s.students} students have applied to at least one posting ({s.avg_applications_per_student} applications per student on average).</p>
    </>
  )
}

const Table = ({ cols, rows }) => (
  <div className="card tablewrap">
    <table>
      <thead><tr>{cols.map(([h, , num]) => <th key={h} className={num ? 'num' : ''}>{h}</th>)}</tr></thead>
      <tbody>{rows.map((r, i) => <tr key={i}>{cols.map(([h, get, num]) => <td key={h} className={num ? 'num' : ''}>{get(r)}</td>)}</tr>)}</tbody>
    </table>
  </div>
)

const Empty = () => <div className="card"><p className="muted">No data yet.</p></div>

function Departments({ rows }) {
  if (!rows.length) return <Empty />
  return (
    <>
      <div className="card"><h3>Placement percentage by department</h3>
        <Bars rows={rows} value={(r) => r.placement_percent} text={(r) => r.department} max={100} good /></div>
      <Table rows={rows} cols={[['Department', (r) => r.department], ['Students', (r) => r.students, 1], ['Placed', (r) => r.placed, 1], ['Placement %', (r) => `${r.placement_percent}%`, 1],
        ['Applications', (r) => r.applications, 1], ['Selected', (r) => r.selected, 1], ['Avg CGPA', (r) => r.avg_cgpa, 1]]} />
    </>
  )
}

function Companies({ rows }) {
  if (!rows.length) return <Empty />
  return (
    <>
      <div className="card"><h3>Candidates selected per company</h3><Bars rows={rows} value={(r) => r.selected} text={(r) => r.company_name} good /></div>
      <Table rows={rows} cols={[['Company', (r) => r.company_name], ['Jobs', (r) => r.jobs, 1], ['Applications', (r) => r.applications, 1], ['Shortlisted', (r) => r.shortlisted, 1],
        ['Interviewed', (r) => r.interviewed, 1], ['Selected', (r) => r.selected, 1], ['Offers', (r) => r.offers_issued, 1], ['Accepted', (r) => r.offers_accepted, 1], ['Selection %', (r) => `${r.selection_rate}%`, 1]]} />
    </>
  )
}

function Drives({ rows }) {
  if (!rows.length) return <Empty />
  return <Table rows={rows} cols={[['Drive', (r) => r.title], ['Company', (r) => r.company_name], ['Date', (r) => fmtDateTime(r.drive_date)], ['Eligible', (r) => r.eligible_students, 1],
    ['Registered', (r) => r.registered, 1], ['Registration %', (r) => `${r.registration_rate}%`, 1], ['Present', (r) => r.present, 1], ['Absent', (r) => r.absent, 1],
    ['Attendance %', (r) => (r.started ? `${r.attendance_percent}%` : 'Not started'), 1]]} />
}

function Jobs({ rows }) {
  if (!rows.length) return <Empty />
  return <Table rows={rows} cols={[['Posting', (r) => r.title], ['Company', (r) => r.company_name], ['Applicants', (r) => r.applicants, 1], ['Shortlisted', (r) => r.shortlisted, 1],
    ['In interview', (r) => r.interviewed, 1], ['Selected', (r) => r.selected, 1], ['Rejected', (r) => r.rejected, 1]]} />
}

const SAMPLE = JSON.stringify({
  title: '', description: '', source: 'Data Science team', approved_by: '',
  metrics: [{ label: 'Example metric', value: 0, unit: '%' }],
}, null, 2)

function Analytics({ onMsg }) {
  const [items, setItems] = useState(null)
  const [text, setText] = useState(SAMPLE)
  const load = useCallback(() => api.get('/admin/analytics').then((r) => setItems(r.data)).catch((e) => onMsg(false, errorMessage(e))), [onMsg])
  useEffect(() => { load() }, [load])

  const submit = async (e) => {
    e.preventDefault()
    let body
    try { body = JSON.parse(text) } catch { return onMsg(false, 'The text is not valid JSON') }
    try { await api.post('/admin/analytics', body); onMsg(true, 'Analytics output imported'); setText(SAMPLE); load() } catch (err) { onMsg(false, errorMessage(err)) }
  }
  const remove = async (a) => {
    if (!window.confirm(`Remove “${a.title}”?`)) return
    try { await api.delete(`/admin/analytics/${a.id}`); load() } catch (err) { onMsg(false, errorMessage(err)) }
  }
  const upload = (e) => { const f = e.target.files[0]; if (f) f.text().then(setText) }

  return (
    <>
      {items?.length === 0 && <Empty />}
      {items?.map((a) => (
        <div className="card" key={a.id}>
          <div className="row between"><h3>{a.title}</h3><button className="btn small danger" onClick={() => remove(a)}>Remove</button></div>
          <p className="muted">Source: {a.source} · Approved by {a.approved_by} · imported {fmtDateTime(a.created_at)}</p>
          {a.description && <p>{a.description}</p>}
          {a.metrics.map((m, i) => <div className="metric" key={i}><span>{m.label}</span><b>{m.value}{m.unit ? ` ${m.unit}` : ''}</b></div>)}
        </div>
      ))}
      <form className="card form wide" onSubmit={submit}>
        <h3>Import an approved analytics output</h3>
        <p className="muted">Only results the data science team has approved should be imported. Name the approver; metrics are shown to the placement cell exactly as supplied.</p>
        <input type="file" accept=".json,application/json" className="file" onChange={upload} />
        <textarea rows={10} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} style={{ fontFamily: 'monospace' }} />
        <div><button className="btn">Import</button></div>
      </form>
    </>
  )
}

export default function ReportsPanel() {
  const [tab, setTab] = useState('overview')
  const [data, setData] = useState({})
  const [msg, setMsg] = useState(null)
  const onMsg = useCallback((ok, text) => setMsg({ ok, text }), [])

  useEffect(() => {
    if (tab === 'analytics' || data[tab]) return
    const url = tab === 'overview' ? '/admin/reports/placement-stats' : `/admin/reports/${tab}`
    api.get(url).then((r) => setData((d) => ({ ...d, [tab]: r.data }))).catch((e) => onMsg(false, errorMessage(e)))
  }, [tab, data, onMsg])

  const exportable = ['departments', 'companies', 'drives', 'applications'].includes(tab)
  const reminders = async () => {
    try { const r = (await api.post('/admin/reminders/run')).data; onMsg(true, `Reminders sent: ${r.interviews} interview, ${r.drives} drive`) } catch (e) { onMsg(false, errorMessage(e)) }
  }

  return (
    <div className="stack">
      <div className="row between">
        <div className="tabs wrap">{TABS.map(([id, text]) => <button key={id} className={`tab ${tab === id ? 'active' : ''}`} onClick={() => { setMsg(null); setTab(id) }}>{text}</button>)}</div>
        <div className="row">
          {exportable && <button className="btn small outline" onClick={() => downloadFile(`/admin/reports/${tab}/export`, `${tab}_report.csv`).catch((e) => onMsg(false, errorMessage(e)))}>Export CSV</button>}
          <button className="btn small" onClick={reminders} title="Send reminders for interviews and drives in the next 24 hours">Send reminders now</button>
        </div>
      </div>
      {msg && <div className={`alert ${msg.ok ? 'ok' : 'error'}`}>{msg.text}</div>}
      {tab !== 'analytics' && !data[tab] && <p className="muted">Loading…</p>}
      {tab === 'overview' && data.overview && <Overview s={data.overview} />}
      {tab === 'departments' && data.departments && <Departments rows={data.departments} />}
      {tab === 'companies' && data.companies && <Companies rows={data.companies} />}
      {tab === 'drives' && data.drives && <Drives rows={data.drives} />}
      {tab === 'applications' && data.applications && <Jobs rows={data.applications} />}
      {tab === 'analytics' && <Analytics onMsg={onMsg} />}
    </div>
  )
}
