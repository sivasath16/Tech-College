import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import api from '../api'

// Unread-count badge in the navigation bar; refreshes every 30 seconds and when the inbox changes.
export default function NotificationBell() {
  const [unread, setUnread] = useState(0)
  useEffect(() => {
    const load = () => api.get('/notifications/unread-count').then((r) => setUnread(r.data.unread)).catch(() => {})
    load()
    const timer = setInterval(load, 30000)
    window.addEventListener('notifications-changed', load)
    return () => { clearInterval(timer); window.removeEventListener('notifications-changed', load) }
  }, [])
  return (
    <Link to="/notifications" className="bell" aria-label={`Notifications, ${unread} unread`}>
      🔔{unread > 0 && <b className="pill">{unread > 99 ? '99+' : unread}</b>}
    </Link>
  )
}
