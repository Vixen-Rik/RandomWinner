import { useEffect, useState } from 'react'
import { BrowserRouter, Link, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { createRoot } from 'react-dom/client'
import DashboardPage from './pages/Dashboard'
import Login from './pages/Login'
import { CreateRafflePage, RafflesPage } from './pages/Raffles'
import RaffleDetailPage from './pages/RaffleDetail'
import { AuditPage, BackupsPage, HistoryPage, SettingsPage } from './pages/System'
import { Layout, Spinner } from './components/ui'
import { api, clearToken, getToken } from './api/client'
import './styles.css'

function NotImplementedPage() {
  const location = useLocation()
  return (
    <div className="fade-in">
      <div className="topbar">
        <div>
          <h1 className="page-title">Раздел в разработке</h1>
          <div className="page-sub">Маршрут: {location.pathname}</div>
        </div>
      </div>
      <div className="card">
        <p>Этот раздел пока не подключён к интерфейсу. Серверные API для работы с розыгрышами доступны, но пользовательский экран ещё предстоит реализовать.</p>
        <div style={{ marginTop: 16 }}>
          <Link to="/" className="btn btn-primary">Вернуться на главную</Link>
        </div>
      </div>
    </div>
  )
}

function AppRoutes() {
  const location = useLocation()
  const navigate = useNavigate()
  const [username, setUsername] = useState<string | null>(null)
  const [checkingSession, setCheckingSession] = useState(true)

  useEffect(() => {
    let active = true
    if (!getToken()) {
      setCheckingSession(false)
      return () => { active = false }
    }

    api.me()
      .then((me) => { if (active) setUsername(me.username) })
      .catch(() => { if (active) clearToken() })
      .finally(() => { if (active) setCheckingSession(false) })

    return () => { active = false }
  }, [])

  if (checkingSession) return <Spinner />

  if (location.pathname === '/login') {
    if (username) return <Navigate to="/" replace />
    return <Login onLogin={(name) => {
      setUsername(name)
      navigate('/', { replace: true })
    }} />
  }

  if (!username) return <Navigate to="/login" replace />

  return (
    <Layout username={username} onLogout={() => {
      setUsername(null)
      navigate('/login', { replace: true })
    }}>
      <Routes>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/raffles" element={<RafflesPage />} />
        <Route path="/raffles/new" element={<CreateRafflePage />} />
        <Route path="/raffles/:id" element={<RaffleDetailPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/backups" element={<BackupsPage />} />
        <Route path="/audit" element={<AuditPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="*" element={<NotImplementedPage />} />
      </Routes>
    </Layout>
  )
}

function App() {
  return (
    <BrowserRouter>
      <AppRoutes />
    </BrowserRouter>
  )
}

createRoot(document.getElementById('root')!).render(
  <App />
)
