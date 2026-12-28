import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { ApiError, api, AuditEntry, BackupRecord, Draw, Raffle, UploadedBackup } from '../api/client'
import { actionLabel } from './Dashboard'
import { Empty, Spinner } from '../components/ui'
import { clearToken } from '../api/client'

function message(error: unknown): string {
  if (error instanceof ApiError) {
    if (typeof error.detail === 'string') return error.detail
    return error.message
  }
  return 'Не удалось выполнить операцию.'
}

const BACKUP_KINDS: Record<string, string> = {
  manual: 'Вручную', auto: 'Автоматически', 'pre-restore': 'Перед заменой', uploaded: 'Загружена',
}

export function HistoryPage() {
  const [rows, setRows] = useState<{ raffle: Raffle; draw: Draw }[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      const raffles: Raffle[] = await api.listRaffles('all')
      const grouped = await Promise.all(raffles.map(async (raffle: Raffle): Promise<{ raffle: Raffle; draw: Draw }[]> => {
        const draws: Draw[] = await api.drawHistory(raffle.id)
        return draws.map((draw: Draw) => ({ raffle, draw }))
      }))
      setRows(grouped.flat().sort((a, b) => b.draw.conducted_at.localeCompare(a.draw.conducted_at)))
    } catch (ex) {
      setError(message(ex))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void load() }, [load])

  return (
    <div className="fade-in">
      <div className="topbar">
        <div><h1 className="page-title">История результатов</h1><div className="page-sub">Все проведённые запуски розыгрышей</div></div>
        <button className="btn" onClick={() => void load()} disabled={loading}>Обновить</button>
      </div>
      {error && <div className="alert alert-error">⛔ {error}</div>}
      <div className="card">
        {loading ? <Spinner /> : rows.length === 0 ? <Empty icon="🏆" text="Пока нет проведённых розыгрышей." /> : rows.map(({ raffle, draw }) => (
          <div className="list-link" key={draw.id}>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div className="ll-name">
                <Link to={`/raffles/${raffle.id}`}>{raffle.name}</Link>
                <span className="tag"> · запуск #{draw.id}</span>
              </div>
              <div className="tag">{draw.conducted_at} · участников: {draw.participants_count} · номерков: {draw.tickets_count}</div>
              <div className="tag" style={{ whiteSpace: 'normal' }}>
                {draw.winners.map((winner) => `${winner.place}. №${winner.ticket_number} — ${winner.full_name} (${winner.phone_masked})`).join(' · ')}
              </div>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              <button className="btn btn-sm" onClick={() => void api.downloadProtocol(draw.id)}>Протокол</button>
              <button className="btn btn-sm" onClick={() => void api.downloadResultsCsv(draw.id)}>CSV</button>
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}

export function BackupsPage() {
  const [backups, setBackups] = useState<BackupRecord[]>([])
  const [note, setNote] = useState('')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [success, setSuccess] = useState('')
  const [uploaded, setUploaded] = useState<UploadedBackup | null>(null)
  const [verification, setVerification] = useState<Record<number, string>>({})

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setBackups(await api.listBackups())
    } catch (ex) {
      setError(message(ex))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { void load() }, [load])

  async function create() {
    setBusy(true); setError(''); setSuccess('')
    try {
      await api.createBackup(note.trim())
      setNote('')
      setSuccess('Резервная копия создана.')
      await load()
    } catch (ex) {
      setError(message(ex))
    } finally {
      setBusy(false)
    }
  }

  async function verify(id: number) {
    setBusy(true); setError('')
    try {
      const result = await api.verifyBackup(id)
      setVerification((current) => ({ ...current, [id]: result.message }))
    } catch (ex) {
      setError(message(ex))
    } finally {
      setBusy(false)
    }
  }

  async function restore(backup: BackupRecord) {
    const entered = window.prompt(`Для восстановления введите точное имя файла:\n${backup.filename}`)
    if (entered === null) return
    if (entered.trim() !== backup.filename) {
      setError('Имя файла не совпадает. Восстановление отменено.')
      return
    }
    await runRestore(backup.id, backup.filename)
  }

  async function upload(file: File) {
    setBusy(true); setError(''); setSuccess(''); setUploaded(null)
    try {
      setUploaded(await api.uploadBackup(file))
      await load()
    } catch (ex) {
      setError(message(ex))
    } finally {
      setBusy(false)
    }
  }

  async function runRestore(id: number, filename: string) {
    setBusy(true); setError(''); setSuccess('')
    try {
      await api.restoreBackup(id, filename)
      clearToken()
      window.alert('Данные восстановлены. Выполните повторный вход.')
      window.location.assign('/login')
    } catch (ex) {
      setError(message(ex))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fade-in">
      <div className="topbar">
        <div><h1 className="page-title">Резервные копии</h1><div className="page-sub">Создание, проверка и восстановление базы данных</div></div>
        <button className="btn" onClick={() => void load()} disabled={loading}>Обновить</button>
      </div>
      {error && <div className="alert alert-error">⛔ {error}</div>}
      {success && <div className="alert alert-success">{success}</div>}
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-title">Создать резервную копию</div>
        <div className="field">
          <label>Примечание (необязательно)</label>
          <input className="input" value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} />
        </div>
        <button className="btn btn-primary" onClick={() => void create()} disabled={busy}>Создать копию</button>
      </div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="card-title">Загрузить копию с другого компьютера</div>
        <p className="hint" style={{ marginBottom: 12 }}>На другом компьютере нажмите «Создать копию», затем «Скачать», и выберите этот файл здесь. Сначала покажем, что внутри, и только потом спросим о замене.</p>
        <input className="input" type="file" accept=".db" aria-label="Файл резервной копии" disabled={busy}
          onChange={(e) => {
            const file = e.target.files?.[0]
            e.target.value = ''
            if (file) void upload(file)
          }} />
        {uploaded && (
          <div style={{ marginTop: 14 }}>
            <div className="alert alert-success">Копия подходит. Розыгрышей: {uploaded.raffles}, участников: {uploaded.participants}, номерков: {uploaded.tickets}, проведённых запусков: {uploaded.draws}.</div>
            <p className="hint" style={{ margin: '10px 0' }}>При замене все нынешние данные сменятся данными из копии. Текущая база сохранится в списке ниже. Входить нужно будет с паролем из загруженной копии.</p>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button className="btn btn-danger" disabled={busy} onClick={() => void runRestore(uploaded.id, uploaded.filename)}>Заменить данные</button>
              <button className="btn" disabled={busy} onClick={() => setUploaded(null)}>Не сейчас</button>
            </div>
          </div>
        )}
      </div>
      <div className="card">
        <div className="card-title">Сохранённые копии</div>
        {loading ? <Spinner /> : backups.length === 0 ? <Empty icon="💾" text="Резервных копий пока нет." /> : (
          <div className="table-wrap">
            <table className="tbl">
              <thead><tr><th>Файл</th><th>Создана</th><th>Тип</th><th>Размер</th><th>Примечание</th><th>Действия</th></tr></thead>
              <tbody>{backups.map((backup) => (
                <tr key={backup.id}>
                  <td>{backup.filename}</td>
                  <td className="mono">{backup.created_at}</td>
                  <td>{BACKUP_KINDS[backup.kind] || backup.kind}</td>
                  <td>{(backup.size_bytes / 1024).toFixed(1)} КБ</td>
                  <td>{backup.note}</td>
                  <td>
                    <div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                      <button className="btn btn-sm" disabled={busy} onClick={() => void verify(backup.id)}>Проверить</button>
                      <button className="btn btn-sm" disabled={busy} onClick={() => void api.downloadBackup(backup.id)}>Скачать</button>
                      <button className="btn btn-sm btn-danger" disabled={busy} onClick={() => void restore(backup)}>Восстановить</button>
                    </div>
                    {verification[backup.id] && <div className="hint">{verification[backup.id]}</div>}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

export function AuditPage() {
  const [items, setItems] = useState<AuditEntry[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [action, setAction] = useState('')

  const load = useCallback(async () => {
    setLoading(true); setError('')
    try {
      setItems(await api.audit(500, action))
    } catch (ex) {
      setError(message(ex))
    } finally {
      setLoading(false)
    }
  }, [action])

  useEffect(() => { void load() }, [load])

  return (
    <div className="fade-in">
      <div className="topbar">
        <div><h1 className="page-title">Журнал действий</h1><div className="page-sub">История действий администратора</div></div>
        <button className="btn" onClick={() => void load()} disabled={loading}>Обновить</button>
      </div>
      {error && <div className="alert alert-error">⛔ {error}</div>}
      <div className="card">
        <div className="field" style={{ maxWidth: 360 }}>
          <label>Фильтр по действию</label>
          <select className="select" value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">Все действия</option>
            {['login','change_password','create_raffle','update_raffle','archive_raffle','unarchive_raffle','delete_raffle','add_participant','edit_participant','delete_participant','conduct_draw','create_backup','upload_backup','restore_backup','import_participants'].map((value) => <option key={value} value={value}>{actionLabel(value)}</option>)}
          </select>
        </div>
        {loading ? <Spinner /> : items.length === 0 ? <Empty icon="📋" text="Записей пока нет." /> : (
          <div className="table-wrap">
            <table className="tbl">
              <thead><tr><th>Дата</th><th>Пользователь</th><th>Действие</th><th>Детали</th><th>Розыгрыш</th></tr></thead>
              <tbody>{items.map((item) => <tr key={item.id}>
                <td className="mono">{item.created_at}</td><td>{item.admin_username}</td>
                <td>{actionLabel(item.action)}</td><td>{item.details}</td>
                <td>{item.raffle_id ? <Link to={`/raffles/${item.raffle_id}`}>#{item.raffle_id}</Link> : '—'}</td>
              </tr>)}</tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

export function SettingsPage() {
  const [settings, setSettings] = useState<Record<string, string | number> | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    api.settings().then(setSettings).catch((ex) => setError(message(ex)))
  }, [])

  return (
    <div className="fade-in">
      <div className="topbar"><div><h1 className="page-title">Настройки</h1><div className="page-sub">Текущая конфигурация системы</div></div></div>
      {error && <div className="alert alert-error">⛔ {error}</div>}
      {!settings && !error ? <Spinner /> : settings && (
        <div className="card" style={{ maxWidth: 720 }}>
          <div className="card-title">Параметры приложения</div>
          <div className="list-link"><span>Название приложения</span><b>{settings.app_name}</b></div>
          <div className="list-link"><span>Интервал автобэкапа</span><b>{settings.auto_backup_interval_minutes} мин.</b></div>
          <div className="list-link"><span>Хранить резервных копий</span><b>{settings.max_backups_keep}</b></div>
          <div className="list-link"><span>Срок сессии</span><b>{settings.session_hours} ч.</b></div>
          <p className="hint" style={{ marginTop: 12 }}>Изменение системных переменных выполняется в окружении сервера. Секреты и полные пути к файлам в интерфейсе не отображаются.</p>
        </div>
      )}
    </div>
  )
}
