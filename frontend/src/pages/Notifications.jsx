import { useCallback, useEffect, useState } from 'react'
import api, { errorMessage } from '../api'
import { fmtDateTime, label } from '../components/student/format'

const ICON = {
  NEW_JOB: '💼', NEW_DRIVE: '📅', APPLICATION_STATUS: '📋', INTERVIEW: '🗓', INTERVIEW_REMINDER: '⏰',
  DRIVE_REMINDER: '⏰', OFFER: '📄', JOB_REVIEW: '✅', APPLICATION: '👤',
}
const EMAIL = { SENT: ['good', 'Emailed'], FAILED: ['bad', 'Email failed'], PENDING: ['warn', 'Email queued'] }

export default function Notifications() {
  const [items, setItems] = useState(null)
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    try { setItems((await api.get('/notifications', { params: { unread_only: unreadOnly || undefined } })).data) } catch (e) { setError(errorMessage(e)) }
  }, [unreadOnly])
  useEffect(() => { load() }, [load])

  const changed = () => { load(); window.dispatchEvent(new Event('notifications-changed')) }
  const read = async (n) => { if (!n.is_read) { await api.post(`/notifications/${n.id}/read`).catch(() => {}); changed() } }
  const readAll = async () => { await api.post('/notifications/read-all').catch(() => {}); changed() }

  return (
    <div className="stack">
      <div className="row between">
        <h2>Notifications</h2>
        <div className="row">
          <div className="tabs">
            <button className={`tab ${!unreadOnly ? 'active' : ''}`} onClick={() => setUnreadOnly(false)}>All</button>
            <button className={`tab ${unreadOnly ? 'active' : ''}`} onClick={() => setUnreadOnly(true)}>Unread</button>
          </div>
          <button className="btn small outline" onClick={readAll}>Mark all as read</button>
        </div>
      </div>
      {error && <div className="alert error">{error}</div>}
      {items === null && <p className="muted">Loading…</p>}
      {items?.length === 0 && <div className="card"><p className="muted">{unreadOnly ? 'You are all caught up.' : 'No notifications yet.'}</p></div>}
      {items?.map((n) => (
        <div className={`card notice ${n.is_read ? '' : 'unread'}`} key={n.id} onClick={() => read(n)}>
          <span className="icon">{ICON[n.kind] || '🔔'}</span>
          <div className="grow">
            <b>{n.title}</b>
            <p>{n.message}</p>
            <p className="muted">{fmtDateTime(n.created_at)} · {label(n.kind)}{EMAIL[n.email_status] && <> · <span className={`badge ${EMAIL[n.email_status][0]}`}>{EMAIL[n.email_status][1]}</span></>}</p>
          </div>
          {!n.is_read && <span className="dot" title="Unread" />}
        </div>
      ))}
    </div>
  )
}
