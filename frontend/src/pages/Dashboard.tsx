import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, Dashboard, AuditEntry } from '../api/client'
import { Spinner, Empty } from '../components/ui'

export default function DashboardPage() {
  const nav = useNavigate()
  const [d, setD] = useState<Dashboard | null>(null)
  const [audit, setAudit] = useState<AuditEntry[]>([])
  const [err, setErr] = useState('')

  useEffect(() => {
    Promise.all([api.dashboard(), api.audit(6)])
      .then(([dd, aa]) => { setD(dd); setAudit(aa) })
      .catch((ex) => setErr(ex instanceof ApiError ? String(ex.message) : 'Ошибка загрузки'))
  }, [])

  if (err) return <div className="alert alert-error">⛔ {err}</div>
  if (!d) return <Spinner />

  const stats = [
    { label: 'Всего розыгрышей', value: d.raffles_total, icon: '🎪', to: '/raffles' },
    { label: 'Активные розыгрыши', value: d.raffles_active, icon: '🟢', to: '/raffles?status=active' },
    { label: 'Участников всего', value: d.participants_total, icon: '👥', to: '/raffles' },
    { label: 'Номерков выдано', value: `${d.tickets_total}`, icon: '🎟️', to: '/raffles' },
  ]

  return (
    <div className="fade-in">
      <div className="topbar">
        <div>
          <h1 className="page-title">Главная панель</h1>
          <div className="page-sub">Обзор системы розыгрышей Aroma Shopping</div>
        </div>
        <Link to="/raffles/new" className="btn btn-primary">➕ Создать розыгрыш</Link>
      </div>

      <div className="grid grid-4">
        {stats.map((s) => (
          <div key={s.label} className="card stat" style={{ cursor: 'pointer' }} onClick={() => nav(s.to)}>
            <div className="icon">{s.icon}</div>
            <div className="label">{s.label}</div>
            <div className="value">{s.value}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-2" style={{ marginTop: 16 }}>
        <div className="card">
          <div className="card-title">🏆 Последние проведённые розыгрыши
            <Link to="/history" className="btn btn-sm btn-ghost">Все →</Link>
          </div>
          {d.recent_draws.length === 0 && <Empty icon="🏆" text="Розыгрыши ещё не проводились" />}
          {d.recent_draws.map((r) => (
            <div className="list-link" key={r.id}>
              <div style={{ minWidth: 0 }}>
                <div className="ll-name">
                  <Link to={`/raffles/${r.raffle_id}?tab=history`}>{r.raffle_name}</Link>
                  <span className="tag"> · победителей: {r.winners_count}</span>
                </div>
                <div className="tag" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {r.summary}
                </div>
              </div>
              <div className="ll-time">{r.conducted_at}</div>
            </div>
          ))}
        </div>

        <div className="card">
          <div className="card-title">📋 Последние действия администратора
            <Link to="/audit" className="btn btn-sm btn-ghost">Журнал →</Link>
          </div>
          {audit.length === 0 && <Empty icon="📋" text="Действий пока не зафиксировано" />}
          {audit.map((a) => (
            <div className="list-link" key={a.id}>
              <div style={{ minWidth: 0 }}>
                <div className="ll-name">{actionLabel(a.action)}</div>
                <div className="tag" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{a.details}</div>
              </div>
              <div className="ll-time">{a.created_at}</div>
            </div>
          ))}
        </div>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-title">⚡ Быстрые переходы</div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <Link to="/raffles" className="btn">🎟️ Все розыгрыши</Link>
          <Link to="/raffles/new" className="btn">➕ Новый розыгрыш</Link>
          <Link to="/history" className="btn">🏆 История результатов</Link>
          <Link to="/backups" className="btn">💾 Резервные копии</Link>
          <Link to="/audit" className="btn">📋 Журнал действий</Link>
          <Link to="/settings" className="btn">⚙️ Настройки</Link>
        </div>
      </div>
    </div>
  )
}

export function actionLabel(a: string): string {
  const map: Record<string, string> = {
    login: 'Вход в систему', logout: 'Выход', change_password: 'Смена пароля',
    create_raffle: 'Создан розыгрыш', update_raffle: 'Изменён розыгрыш',
    archive_raffle: 'Розыгрыш архивирован', unarchive_raffle: 'Розыгрыш из архива восстановлен',
    delete_raffle: 'Удалён розыгрыш', add_participant: 'Добавлен участник',
    edit_participant: 'Изменён участник', delete_participant: 'Удалён участник',
    cancel_ticket: 'Номерок отменён', restore_ticket: 'Номерок восстановлен',
    deactivate_participant: 'Участник снят с участия', activate_participant: 'Участник возвращён в участие',
    conduct_draw: 'Проведён розыгрыш', create_backup: 'Создана резервная копия',
    upload_backup: 'Загружена резервная копия',
    restore_backup: 'Восстановление из копии', import_participants: 'Импорт участников',
  }
  return map[a] || a
}
