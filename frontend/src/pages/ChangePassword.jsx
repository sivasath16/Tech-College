import { useState } from 'react'
import { Link } from 'react-router-dom'
import api, { errorMessage } from '../api'
import Field from '../components/Field'
import { homeFor } from '../components/ProtectedRoute'
import { useAuth } from '../context/AuthContext'

const RULE = /^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).{8,64}$/

export default function ChangePassword() {
  const { user } = useAuth()
  const [form, setForm] = useState({ current_password: '', new_password: '', confirm: '' })
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  const submit = async (e) => {
    e.preventDefault()
    setMsg(null)
    if (!RULE.test(form.new_password)) return setMsg({ ok: false, text: 'New password must be 8-64 characters with an upper case letter, a lower case letter and a digit.' })
    if (form.new_password !== form.confirm) return setMsg({ ok: false, text: 'The new passwords do not match.' })
    setBusy(true)
    try {
      const { data } = await api.post('/auth/change-password', { current_password: form.current_password, new_password: form.new_password })
      localStorage.setItem('token', data.access_token) // other sessions are signed out; keep this one
      setForm({ current_password: '', new_password: '', confirm: '' })
      setMsg({ ok: true, text: 'Password changed. You were signed out on all other devices.' })
    } catch (err) {
      setMsg({ ok: false, text: errorMessage(err) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="card form narrow" onSubmit={submit}>
      <h2>Change password</h2>
      <p className="muted">Signed in as {user?.email}</p>
      {msg && <div className={`alert ${msg.ok ? 'ok' : 'error'}`}>{msg.text}</div>}
      <Field label="Current password"><input type="password" required autoComplete="current-password" value={form.current_password} onChange={set('current_password')} /></Field>
      <Field label="New password"><input type="password" required autoComplete="new-password" value={form.new_password} onChange={set('new_password')} /></Field>
      <Field label="Confirm new password"><input type="password" required autoComplete="new-password" value={form.confirm} onChange={set('confirm')} /></Field>
      <button className="btn" disabled={busy}>{busy ? 'Saving…' : 'Change password'}</button>
      <p className="muted"><Link to={homeFor(user?.role)}>← Back to dashboard</Link></p>
    </form>
  )
}
