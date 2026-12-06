import { FormEvent, useState } from 'react'
import { api, ApiError, clearToken, setToken } from '../api/client'
import { Spinner } from '../components/ui'

export default function Login({ onLogin }: { onLogin: (username: string) => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [persist, setPersist] = useState(false)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [warnDefault, setWarnDefault] = useState(false)

  async function submit(e: FormEvent) {
    e.preventDefault()
    setErr(''); setBusy(true)
    try {
      const r = await api.login(username.trim(), password)
      setToken(r.token, persist)
      if (r.must_change_password) {
        // Не выпускаем из экрана: сначала обязательная смена пароля
        setWarnDefault(true)
        setBusy(false)
        return
      }
      onLogin(r.username)
    } catch (ex) {
      setErr(ex instanceof ApiError ? String(typeof ex.detail === 'string' ? ex.detail : ex.message) : 'Ошибка входа')
      setBusy(false)
    }
  }

  async function changeNow(e: FormEvent) {
    e.preventDefault()
    setErr(''); setBusy(true)
    try {
      const f = new FormData(e.target as HTMLFormElement)
      const newPassword = String(f.get('new1') || '')
      const confirmPassword = String(f.get('new2') || '')
      if (newPassword !== confirmPassword) {
        setErr('Новые пароли не совпадают.')
        setBusy(false)
        return
      }
      if (new TextEncoder().encode(newPassword).length > 72) {
        setErr('Пароль не должен превышать 72 байта в UTF-8.')
        setBusy(false)
        return
      }
      await api.changePassword(String(f.get('old')), newPassword)
      // Backend revokes every active session after a password change.
      clearToken()
      alert('Пароль изменён. Войдите с новым паролем.')
      setWarnDefault(false); setPassword(''); setBusy(false)
    } catch (ex) {
      setErr(ex instanceof ApiError ? (typeof ex.detail === 'string' ? ex.detail : 'Ошибка смены пароля') : 'Ошибка')
      setBusy(false)
    }
  }

  return (
    <div className="login-page">
      <div className="card login-card fade-in">
        <div className="login-brand">
          <img src="/logo.svg" alt="Aroma Shopping" />
          <h1>Aroma Shopping</h1>
          <p>Система управления розыгрышами</p>
        </div>
        {busy && <Spinner />}
        {!busy && !warnDefault && (
          <form onSubmit={submit}>
            {err && <div className="alert alert-error"><span className="a-icon">⛔</span><span>{err}</span></div>}
            <div className="field">
              <label>Логин администратора <span className="req">*</span></label>
              <input className="input" value={username} onChange={(e) => setUsername(e.target.value)}
                autoComplete="username" required autoFocus />
            </div>
            <div className="field">
              <label>Пароль <span className="req">*</span></label>
              <input className="input" type="password" value={password}
                onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
            </div>
            <div className="checkbox-row">
              <input id="persist" type="checkbox" checked={persist} onChange={(e) => setPersist(e.target.checked)} />
              <label htmlFor="persist">
                <div className="cb-label">Запомнить вход на этом устройстве</div>
                <div className="cb-hint">Токен сессии хранится до истечения срока (12 часов)</div>
              </label>
            </div>
            <div className="modal-actions" style={{ justifyContent: 'stretch' }}>
              <button className="btn btn-primary" style={{ width: '100%' }} disabled={!username || !password}>
                Войти
              </button>
            </div>
          </form>
        )}
        {!busy && warnDefault && (
          <form onSubmit={changeNow}>
            <div className="alert alert-warn">
              <span className="a-icon">🔐</span>
              <span><b>Обязательная смена пароля.</b> Используется пароль первичной настройки или прежний слабый пароль.
                Задайте новый пароль длиной не менее 12 символов, чтобы защитить данные участников.</span>
            </div>
            <div className="field">
              <label>Текущий (старый) пароль <span className="req">*</span></label>
              <input className="input" type="password" name="old" required autoFocus />
            </div>
            <div className="field">
              <label>Новый пароль <span className="req">*</span></label>
              <input className="input" type="password" name="new1" minLength={12} maxLength={72} required />
              <div className="hint">Минимум 12 символов, максимум 72 байта в UTF-8. Пароль хранится только в виде bcrypt-хэша.</div>
            </div>
            <div className="field">
              <label>Повторите новый пароль <span className="req">*</span></label>
              <input className="input" type="password" name="new2" minLength={12} maxLength={72} required />
            </div>
            <div className="modal-actions">
              <button className="btn btn-primary">Сменить пароль</button>
            </div>
          </form>
        )}
      </div>
    </div>
  )
}
