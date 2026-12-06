import { ReactNode, useEffect } from 'react'
import { useNavigate, useLocation, NavLink } from 'react-router-dom'
import { api, clearToken, getToken, setUnauthorizedHandler } from '../api/client'

export function Modal({ title, onClose, children, wide = false }: {
  title: string; onClose: () => void; children: ReactNode; wide?: boolean
}) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
  }, [onClose])
  return (
    <div className="modal-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <div className={`modal${wide ? ' modal-lg' : ''}`}>
        <div className="modal-head">
          <h3>{title}</h3>
          <button className="modal-close" onClick={onClose} aria-label="Закрыть">✕</button>
        </div>
        {children}
      </div>
    </div>
  )
}

export function Confirm({ title, danger = false, children, confirmText = 'Подтвердить',
  onConfirm, onCancel, busy = false, disabled = false }: {
  title: string; danger?: boolean; children: ReactNode; confirmText?: string
  onConfirm: () => void; onCancel: () => void; busy?: boolean; disabled?: boolean
}) {
  return (
    <Modal title={title} onClose={onCancel}>
      {children}
      <div className="modal-actions">
        <button className="btn" onClick={onCancel} disabled={busy}>Отмена</button>
        <button className={`btn ${danger ? 'btn-danger' : 'btn-primary'}`}
          onClick={onConfirm} disabled={busy || disabled}>
          {busy ? 'Выполняется…' : confirmText}
        </button>
      </div>
    </Modal>
  )
}

export function Spinner() { return <div className="spinner" /> }

export function Empty({ icon = '📭', text }: { icon?: string; text: string }) {
  return <div className="empty"><div className="e-icon">{icon}</div><div>{text}</div></div>
}

export function StatusBadge({ status }: { status: string }) {
  return status === 'active'
    ? <span className="badge badge-green">Активен</span>
    : <span className="badge badge-gray">В архиве</span>
}

const NAV = [
  { to: '/', label: 'Главная панель', icon: '🏠', end: true },
  { to: '/raffles', label: 'Все розыгрыши', icon: '🎟️' },
  { to: '/raffles/new', label: 'Создать розыгрыш', icon: '➕' },
  { to: '/history', label: 'История результатов', icon: '🏆' },
  { to: '/backups', label: 'Резервные копии', icon: '💾' },
  { to: '/audit', label: 'Журнал действий', icon: '📋' },
  { to: '/settings', label: 'Настройки', icon: '⚙️' },
]

export function Layout({ children, username, onLogout }: {
  children: ReactNode; username: string; onLogout: () => void
}) {
  const nav = useNavigate()
  const loc = useLocation()
  useEffect(() => {
    setUnauthorizedHandler(() => nav('/login', { replace: true }))
  }, [nav])
  // подсветка «Все розыгрыши» для страниц конкретных розыгрышей
  const isActive = (to: string, end?: boolean) =>
    end ? loc.pathname === to
      : to === '/raffles'
        ? loc.pathname.startsWith('/raffles') && loc.pathname !== '/raffles/new'
        : loc.pathname.startsWith(to)
  return (
    <div className="layout">
      <aside className="sidebar" id="sidebar">
        <div className="brand">
          <img src="/logo.svg" alt="Aroma Shopping" />
          <div>
            <div className="brand-name">Aroma Shopping</div>
            <div className="brand-sub">Розыгрыши</div>
          </div>
        </div>
        <nav>
          {NAV.map((n) => (
            <NavLink key={n.to} to={n.to}
              className={`nav-item${isActive(n.to, n.end) ? ' active' : ''}`}>
              <span className="ico">{n.icon}</span>{n.label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-footer">
          <div className="admin-chip">
            <div className="admin-avatar">{username.slice(0, 1).toUpperCase()}</div>
            <div style={{ flex: 1 }}>
              <div style={{ fontWeight: 700, color: 'var(--text)' }}>{username}</div>
              <div style={{ fontSize: 11.5 }}>Администратор</div>
            </div>
            <button className="btn btn-sm btn-ghost" title="Выйти"
              onClick={() => { api.logout().catch(() => {}); clearToken(); onLogout() }}>⎋</button>
          </div>
        </div>
      </aside>
      <main className="main">{children}</main>
    </div>
  )
}

export function hasSession() { return !!getToken() }
