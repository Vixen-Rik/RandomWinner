import { FormEvent, useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, ApiError, Raffle } from '../api/client'
import { Confirm, Empty, Spinner, StatusBadge } from '../components/ui'

type RaffleStatus = 'all' | 'active' | 'archived'

function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    return typeof error.detail === 'string' ? error.detail : error.message
  }
  return 'Не удалось выполнить операцию.'
}

export function RafflesPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const [status, setStatus] = useState<RaffleStatus>(() => {
    const initial = searchParams.get('status')
    return initial === 'active' || initial === 'archived' ? initial : 'all'
  })
  const [raffles, setRaffles] = useState<Raffle[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [pending, setPending] = useState<Raffle | null>(null)
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    setError('')
    try {
      setRaffles(await api.listRaffles(status))
    } catch (ex) {
      setError(errorText(ex))
    } finally {
      setLoading(false)
    }
  }, [status])

  useEffect(() => {
    const params = new URLSearchParams(searchParams)
    const currentStatus = params.get('status') || 'all'
    if (currentStatus === status) return
    if (status === 'all') params.delete('status')
    else params.set('status', status)
    setSearchParams(params, { replace: true })
  }, [status, searchParams, setSearchParams])

  useEffect(() => { void load() }, [load])

  async function toggleArchive() {
    if (!pending) return
    setBusy(true)
    try {
      if (pending.status === 'active') await api.archiveRaffle(pending.id)
      else await api.unarchiveRaffle(pending.id)
      setPending(null)
      await load()
    } catch (ex) {
      setError(errorText(ex))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fade-in">
      <div className="topbar">
        <div>
          <h1 className="page-title">Все розыгрыши</h1>
          <div className="page-sub">Создание и управление розыгрышами Aroma Shopping</div>
        </div>
        <Link to="/raffles/new" className="btn btn-primary">➕ Создать розыгрыш</Link>
      </div>

      <div className="card">
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 16 }}>
          {([
            ['all', 'Все'],
            ['active', 'Активные'],
            ['archived', 'Архив'],
          ] as const).map(([value, label]) => (
            <button key={value} className={`btn btn-sm ${status === value ? 'btn-primary' : ''}`}
              onClick={() => setStatus(value)} aria-pressed={status === value}>
              {label}
            </button>
          ))}
          <button className="btn btn-sm" onClick={() => void load()} disabled={loading}>Обновить</button>
        </div>

        {error && <div className="alert alert-error">⛔ {error}</div>}
        {loading ? <Spinner /> : raffles.length === 0 ? (
          <Empty icon="🎟️" text="В этом разделе пока нет розыгрышей." />
        ) : (
          <div className="table-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Название</th><th>Статус</th><th>Участники</th>
                  <th>Номерки</th><th>Розыгрыши</th><th>Создан</th><th>Действия</th>
                </tr>
              </thead>
              <tbody>
                {raffles.map((raffle) => (
                  <tr key={raffle.id}>
                    <td>
                      <Link to={`/raffles/${raffle.id}`} style={{ fontWeight: 700 }}>
                        {raffle.name}
                      </Link>
                      {raffle.prize_info && <div className="hint">{raffle.prize_info}</div>}
                    </td>
                    <td><StatusBadge status={raffle.status} /></td>
                    <td>{raffle.participants_count}</td>
                    <td>{raffle.tickets_active} / {raffle.tickets_total}</td>
                    <td>{raffle.draws_count}</td>
                    <td className="mono">{raffle.created_at}</td>
                    <td>
                      <button className="btn btn-sm" onClick={() => setPending(raffle)}>
                        {raffle.status === 'active' ? 'В архив' : 'Восстановить'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {pending && (
        <Confirm
          title={pending.status === 'active' ? 'Архивировать розыгрыш?' : 'Восстановить розыгрыш?'}
          confirmText={pending.status === 'active' ? 'Архивировать' : 'Восстановить'}
          busy={busy}
          onCancel={() => setPending(null)}
          onConfirm={() => { void toggleArchive() }}
        >
          <p>Розыгрыш «{pending.name}» будет {pending.status === 'active' ? 'перемещён в архив' : 'возвращён в активные'}.</p>
        </Confirm>
      )}
    </div>
  )
}

export function CreateRafflePage() {
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [prizeInfo, setPrizeInfo] = useState('')
  const [extraInfo, setExtraInfo] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await api.createRaffle({
        name: name.trim(),
        description: description.trim(),
        prize_info: prizeInfo.trim(),
        extra_info: extraInfo.trim(),
      })
      navigate('/raffles', { replace: true })
    } catch (ex) {
      setError(errorText(ex))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="fade-in">
      <div className="topbar">
        <div>
          <h1 className="page-title">Создать розыгрыш</h1>
          <div className="page-sub">Укажите основную информацию. Участников можно добавить после создания.</div>
        </div>
        <Link to="/raffles" className="btn">← К списку</Link>
      </div>
      <form className="card" onSubmit={submit} style={{ maxWidth: 760 }}>
        {error && <div className="alert alert-error">⛔ {error}</div>}
        <div className="field">
          <label>Название розыгрыша <span className="req">*</span></label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)}
            minLength={1} maxLength={200} required autoFocus />
        </div>
        <div className="field">
          <label>Описание</label>
          <textarea className="textarea" value={description}
            onChange={(e) => setDescription(e.target.value)} maxLength={4000} />
        </div>
        <div className="field">
          <label>Призовой фонд</label>
          <textarea className="textarea" value={prizeInfo}
            onChange={(e) => setPrizeInfo(e.target.value)} maxLength={2000} />
        </div>
        <div className="field">
          <label>Дополнительная информация</label>
          <textarea className="textarea" value={extraInfo}
            onChange={(e) => setExtraInfo(e.target.value)} maxLength={2000} />
        </div>
        <div className="modal-actions">
          <Link to="/raffles" className="btn">Отмена</Link>
          <button className="btn btn-primary" disabled={busy || !name.trim()}>
            {busy ? 'Создаём…' : 'Создать розыгрыш'}
          </button>
        </div>
      </form>
    </div>
  )
}
