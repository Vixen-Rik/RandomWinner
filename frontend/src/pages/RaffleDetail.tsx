import { FormEvent, useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ApiError, api, Draw, ImportPreview, ParticipantRow, ParticipantsPage, Raffle } from '../api/client'
import { Confirm, Empty, Spinner, StatusBadge } from '../components/ui'

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (typeof error.detail === 'string') return error.detail
    if (error.detail && typeof error.detail === 'object' && 'message' in error.detail) {
      return String((error.detail as { message: unknown }).message)
    }
    return error.message
  }
  return 'Не удалось выполнить операцию.'
}

function conflictCode(error: unknown): string {
  if (!(error instanceof ApiError) || !error.detail || typeof error.detail !== 'object') return ''
  return 'code' in error.detail ? String((error.detail as { code: unknown }).code) : ''
}

export default function RaffleDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const raffleId = Number(id)
  const [raffle, setRaffle] = useState<Raffle | null>(null)
  const [raffleDraft, setRaffleDraft] = useState<{ name: string; description: string; prize_info: string; extra_info: string } | null>(null)
  const [participants, setParticipants] = useState<ParticipantsPage | null>(null)
  const [history, setHistory] = useState<Draw[]>([])
  const [lastDraw, setLastDraw] = useState<Draw | null>(null)
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [ticketNumber, setTicketNumber] = useState('')
  const [fullName, setFullName] = useState('')
  const [phone, setPhone] = useState('')
  const [comment, setComment] = useState('')
  const [duplicatePhonePending, setDuplicatePhonePending] = useState(false)
  const [editingParticipant, setEditingParticipant] = useState<ParticipantRow | null>(null)
  const [editFullName, setEditFullName] = useState('')
  const [editPhone, setEditPhone] = useState('')
  const [editComment, setEditComment] = useState('')
  const [duplicatePhoneEditPending, setDuplicatePhoneEditPending] = useState(false)
  const [deleteCandidate, setDeleteCandidate] = useState<ParticipantRow | null>(null)
  const [importFile, setImportFile] = useState<File | null>(null)
  const [importPreview, setImportPreview] = useState<ImportPreview | null>(null)
  const [importMessage, setImportMessage] = useState('')
  const [winnersCount, setWinnersCount] = useState(1)
  const [uniqueWinner, setUniqueWinner] = useState(true)

  const load = useCallback(async () => {
    if (!Number.isInteger(raffleId) || raffleId <= 0) {
      setError('Некорректный идентификатор розыгрыша.')
      setLoading(false)
      return
    }
    setLoading(true)
    setError('')
    try {
      const [raffleData, pageData, historyData] = await Promise.all([
        api.getRaffle(raffleId),
        api.participants(raffleId, { search, page, per_page: 50, sort: 'ticket_asc' }),
        api.drawHistory(raffleId),
      ])
      setRaffle(raffleData)
      setParticipants(pageData)
      setHistory(historyData)
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setLoading(false)
    }
  }, [raffleId, search, page])

  useEffect(() => { void load() }, [load])

  async function submitParticipant(event: FormEvent<HTMLFormElement>, allowDuplicatePhone = false) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      await api.addParticipant(raffleId, {
        ticket_number: ticketNumber.trim(),
        full_name: fullName.trim(),
        phone: phone.trim(),
        comment: comment.trim(),
        allow_duplicate_phone: allowDuplicatePhone,
      })
      setTicketNumber('')
      setFullName('')
      setPhone('')
      setComment('')
      setDuplicatePhonePending(false)
      setPage(1)
      await load()
    } catch (ex) {
      if (!allowDuplicatePhone && conflictCode(ex) === 'DUPLICATE_PHONE') {
        setDuplicatePhonePending(true)
      } else {
        setError(errorMessage(ex))
      }
    } finally {
      setBusy(false)
    }
  }

  async function confirmDuplicatePhone() {
    setDuplicatePhonePending(false)
    // The duplicate-phone warning has been reviewed; repeat the same request
    // with an explicit one-time confirmation.
    setBusy(true)
    setError('')
    try {
      await api.addParticipant(raffleId, {
        ticket_number: ticketNumber.trim(),
        full_name: fullName.trim(),
        phone: phone.trim(),
        comment: comment.trim(),
        allow_duplicate_phone: true,
      })
      setTicketNumber('')
      setFullName('')
      setPhone('')
      setComment('')
      setPage(1)
      await load()
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  async function prepareImport() {
    if (!importFile) return
    setBusy(true)
    setError('')
    setImportMessage('')
    try {
      setImportPreview(await api.importPreview(raffleId, importFile))
    } catch (ex) {
      setError(errorMessage(ex))
      setImportPreview(null)
    } finally {
      setBusy(false)
    }
  }

  async function applyImport() {
    if (!importFile || !importPreview) return
    setBusy(true)
    setError('')
    setImportMessage('')
    try {
      const result = await api.importApply(raffleId, importFile)
      setImportMessage(`Импорт завершён: добавлено ${result.added}, пропущено ${result.skipped}.`)
      setImportFile(null)
      setImportPreview(null)
      setPage(1)
      await load()
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  async function runDraw(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setBusy(true)
    try {
      const result = await api.runDraw(raffleId, winnersCount, uniqueWinner)
      setLastDraw(result)
      await load()
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  function startEditRaffle() {
    if (!raffle) return
    setRaffleDraft({
      name: raffle.name,
      description: raffle.description,
      prize_info: raffle.prize_info,
      extra_info: raffle.extra_info,
    })
  }

  async function saveRaffle() {
    if (!raffleDraft) return
    setBusy(true); setError('')
    try {
      await api.updateRaffle(raffleId, {
        name: raffleDraft.name.trim(),
        description: raffleDraft.description.trim(),
        prize_info: raffleDraft.prize_info.trim(),
        extra_info: raffleDraft.extra_info.trim(),
      })
      setRaffleDraft(null)
      await load()
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  function startEditParticipant(participant: ParticipantRow) {
    setEditingParticipant(participant)
    setEditFullName(participant.full_name)
    setEditPhone(participant.phone)
    setEditComment(participant.comment || '')
    setDuplicatePhoneEditPending(false)
  }

  async function saveParticipant(allowDuplicatePhone = false) {
    if (!editingParticipant) return
    setBusy(true); setError('')
    try {
      await api.editParticipant(raffleId, editingParticipant.id, {
        full_name: editFullName.trim(),
        phone: editPhone.trim(),
        comment: editComment.trim(),
        allow_duplicate_phone: allowDuplicatePhone,
      })
      setEditingParticipant(null)
      setDuplicatePhoneEditPending(false)
      await load()
    } catch (ex) {
      if (!allowDuplicatePhone && conflictCode(ex) === 'DUPLICATE_PHONE') {
        setDuplicatePhoneEditPending(true)
      } else {
        setError(errorMessage(ex))
      }
    } finally {
      setBusy(false)
    }
  }

  async function deleteParticipant() {
    if (!deleteCandidate) return
    setBusy(true); setError('')
    try {
      await api.deleteParticipant(raffleId, deleteCandidate.id)
      setDeleteCandidate(null)
      await load()
    } catch (ex) {
      setError(errorMessage(ex))
      setDeleteCandidate(null)
    } finally {
      setBusy(false)
    }
  }

  async function toggleParticipant(participant: ParticipantRow) {
    setBusy(true); setError('')
    try {
      await api.setParticipantActive(raffleId, participant.id, !participant.is_active)
      await load()
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  async function toggleTicket(participant: ParticipantRow, ticket: ParticipantRow['tickets'][number]) {
    setBusy(true); setError('')
    try {
      await api.updateTicket(raffleId, participant.id, ticket.id, ticket.is_active)
      await load()
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  async function deleteRaffle() {
    if (!raffle) return
    const entered = window.prompt(`Для полного удаления введите точное название розыгрыша:\n${raffle.name}`)
    if (entered === null) return
    if (entered.trim() !== raffle.name.trim()) {
      setError('Название не совпадает. Удаление отменено.')
      return
    }
    setBusy(true); setError('')
    try {
      await api.deleteRaffle(raffleId, entered)
      navigate('/raffles', { replace: true })
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  async function archiveAction() {
    if (!raffle) return
    setBusy(true)
    try {
      if (raffle.status === 'active') await api.archiveRaffle(raffleId)
      else await api.unarchiveRaffle(raffleId)
      await load()
    } catch (ex) {
      setError(errorMessage(ex))
    } finally {
      setBusy(false)
    }
  }

  if (loading && !raffle) return <Spinner />
  if (error && !raffle) {
    return <div className="fade-in">
      <div className="alert alert-error">⛔ {error}</div>
      <Link to="/raffles" className="btn">← К списку розыгрышей</Link>
    </div>
  }
  if (!raffle) return <Spinner />

  const participantRows: ParticipantRow[] = participants?.rows || []

  return (
    <div className="fade-in">
      <div className="topbar">
        <div>
          <div className="page-sub"><Link to="/raffles">Все розыгрыши</Link> /</div>
          <h1 className="page-title">{raffle.name}</h1>
          <div className="page-sub"><StatusBadge status={raffle.status} /> · Создан: {raffle.created_at}</div>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button className="btn" onClick={startEditRaffle} disabled={busy}>Изменить</button>
          <button className="btn" onClick={() => void archiveAction()} disabled={busy}>
            {raffle.status === 'active' ? 'В архив' : 'Восстановить'}
          </button>
          <button className="btn btn-danger" onClick={() => void deleteRaffle()} disabled={busy}>
            Удалить
          </button>
          <button className="btn" onClick={() => void api.exportParticipantsCsv(raffleId)}>Экспорт CSV</button>
          <button className="btn" onClick={() => void api.exportParticipantsXlsx(raffleId)}>Экспорт Excel</button>
        </div>
      </div>

      {error && <div className="alert alert-error">⛔ {error}</div>}

      <div className="grid grid-4">
        <div className="card stat"><div className="label">Участников</div><div className="value">{raffle.participants_count}</div></div>
        <div className="card stat"><div className="label">Активные номерки</div><div className="value">{raffle.tickets_active}</div></div>
        <div className="card stat"><div className="label">Всего номерков</div><div className="value">{raffle.tickets_total}</div></div>
        <div className="card stat"><div className="label">Проведено розыгрышей</div><div className="value">{raffle.draws_count}</div></div>
      </div>

      {(raffle.description || raffle.prize_info || raffle.extra_info) && (
        <div className="card" style={{ marginTop: 16 }}>
          {raffle.description && <p>{raffle.description}</p>}
          {raffle.prize_info && <p style={{ marginTop: 8 }}><b>Призы:</b> {raffle.prize_info}</p>}
          {raffle.extra_info && <p style={{ marginTop: 8 }}><b>Дополнительно:</b> {raffle.extra_info}</p>}
        </div>
      )}

      <div className="grid grid-2" style={{ marginTop: 16, alignItems: 'start' }}>
        <form id="participant-form" className="card" onSubmit={(event) => void submitParticipant(event)}>
          <div className="card-title">➕ Добавить участника</div>
          <div className="field">
            <label>Номерок <span className="req">*</span></label>
            <input className="input" value={ticketNumber} onChange={(e) => setTicketNumber(e.target.value)}
              maxLength={32} required disabled={raffle.status !== 'active'} />
          </div>
          <div className="field">
            <label>ФИО <span className="req">*</span></label>
            <input className="input" value={fullName} onChange={(e) => setFullName(e.target.value)}
              minLength={2} maxLength={200} required disabled={raffle.status !== 'active'} />
          </div>
          <div className="field">
            <label>Телефон <span className="req">*</span></label>
            <input className="input" value={phone} onChange={(e) => setPhone(e.target.value)}
              minLength={5} maxLength={32} required disabled={raffle.status !== 'active'} />
          </div>
          <div className="field">
            <label>Комментарий</label>
            <textarea className="textarea" value={comment} onChange={(e) => setComment(e.target.value)}
              maxLength={2000} disabled={raffle.status !== 'active'} />
          </div>
          <button className="btn btn-primary" disabled={busy || raffle.status !== 'active'}>
            {busy ? 'Сохраняем…' : 'Добавить участника'}
          </button>
          {raffle.status !== 'active' && <div className="hint">Архивный розыгрыш недоступен для новых участников и проведения розыгрышей.</div>}
        </form>

        <form className="card" onSubmit={(event) => void runDraw(event)}>
          <div className="card-title">🏆 Провести розыгрыш</div>
          <div className="field">
            <label>Количество победителей</label>
            <input className="input" type="number" min={1} max={1000} value={winnersCount}
              onChange={(e) => setWinnersCount(Number(e.target.value))} required />
          </div>
          <label className="checkbox-row">
            <input type="checkbox" checked={uniqueWinner} onChange={(e) => setUniqueWinner(e.target.checked)} />
            <span><span className="cb-label">Один победитель — одна победа</span><br />
              <span className="cb-hint">Участник не может выиграть несколько мест за один запуск.</span></span>
          </label>
          <div style={{ marginTop: 14 }}>
            <button className="btn btn-draw" disabled={busy || raffle.status !== 'active' || !participants?.stats.tickets_active}>
              {busy ? 'Проводим…' : '🎲 Выбрать победителей'}
            </button>
          </div>
        </form>
      </div>

      {duplicatePhonePending && (
        <Confirm
          title="Телефон уже зарегистрирован"
          confirmText="Добавить ещё один номерок"
          busy={busy}
          onCancel={() => setDuplicatePhonePending(false)}
          onConfirm={() => void confirmDuplicatePhone()}
        >
          <p>Этот телефон уже есть в розыгрыше. Подтверди, что это ещё один номерок существующего участника.</p>
        </Confirm>
      )}

      {raffleDraft && (
        <Confirm
          title="Изменить сведения о розыгрыше"
          confirmText="Сохранить"
          busy={busy}
          disabled={!raffleDraft.name.trim()}
          onCancel={() => setRaffleDraft(null)}
          onConfirm={() => void saveRaffle()}
        >
          <div className="field">
            <label>Название</label>
            <input className="input" value={raffleDraft.name} maxLength={200}
              onChange={(event) => setRaffleDraft((draft) => draft ? { ...draft, name: event.target.value } : draft)} />
          </div>
          <div className="field">
            <label>Описание</label>
            <textarea className="textarea" value={raffleDraft.description} maxLength={4000}
              onChange={(event) => setRaffleDraft((draft) => draft ? { ...draft, description: event.target.value } : draft)} />
          </div>
          <div className="field">
            <label>Призовой фонд</label>
            <textarea className="textarea" value={raffleDraft.prize_info} maxLength={2000}
              onChange={(event) => setRaffleDraft((draft) => draft ? { ...draft, prize_info: event.target.value } : draft)} />
          </div>
          <div className="field">
            <label>Дополнительная информация</label>
            <textarea className="textarea" value={raffleDraft.extra_info} maxLength={2000}
              onChange={(event) => setRaffleDraft((draft) => draft ? { ...draft, extra_info: event.target.value } : draft)} />
          </div>
        </Confirm>
      )}

      {editingParticipant && (
        <Confirm
          title={`Изменить участника — ${editingParticipant.full_name}`}
          confirmText="Сохранить"
          busy={busy}
          disabled={!editFullName.trim() || editFullName.trim().length < 2 || !editPhone.trim()}
          onCancel={() => { setEditingParticipant(null); setDuplicatePhoneEditPending(false) }}
          onConfirm={() => void saveParticipant()}
        >
          <div className="field">
            <label>ФИО</label>
            <input className="input" value={editFullName} maxLength={200}
              onChange={(event) => setEditFullName(event.target.value)} />
          </div>
          <div className="field">
            <label>Телефон</label>
            <input className="input" value={editPhone} maxLength={32}
              onChange={(event) => setEditPhone(event.target.value)} />
          </div>
          <div className="field">
            <label>Комментарий</label>
            <textarea className="textarea" value={editComment} maxLength={2000}
              onChange={(event) => setEditComment(event.target.value)} />
          </div>
          <p className="hint">История уже проведённых розыгрышей сохраняет прежние данные победителя.</p>
        </Confirm>
      )}

      {duplicatePhoneEditPending && editingParticipant && (
        <Confirm
          title="Телефон уже зарегистрирован"
          confirmText="Сохранить всё равно"
          busy={busy}
          onCancel={() => setDuplicatePhoneEditPending(false)}
          onConfirm={() => void saveParticipant(true)}
        >
          <p>Такой телефон уже используется другим участником этого розыгрыша. Подтверди, что это не ошибка.</p>
        </Confirm>
      )}

      {deleteCandidate && (
        <Confirm
          title={`Удалить участника «${deleteCandidate.full_name}»?`}
          danger
          confirmText="Удалить"
          busy={busy}
          onCancel={() => setDeleteCandidate(null)}
          onConfirm={() => void deleteParticipant()}
        >
          <p>Будут удалены карточка участника и все его номерки. Если участник уже выигрывал, сервер запретит удаление, чтобы не повредить историю результатов.</p>
        </Confirm>
      )}

      {lastDraw && (
        <div className="card" style={{ marginTop: 16 }}>
          <div className="card-title">🎉 Результаты последнего розыгрыша</div>
          <div className="hint">Проведён: {lastDraw.conducted_at} · Участников: {lastDraw.participants_count} · Номерков: {lastDraw.tickets_count}</div>
          <div className="table-wrap" style={{ marginTop: 10 }}>
            <table className="tbl"><thead><tr><th>Место</th><th>Номерок</th><th>Победитель</th><th>Телефон</th></tr></thead>
              <tbody>{lastDraw.winners.map((winner) => <tr key={winner.place}>
                <td>{winner.place}</td><td>{winner.ticket_number}</td><td>{winner.full_name}</td><td>{winner.phone_masked}</td>
              </tr>)}</tbody>
            </table>
          </div>
          <div style={{ display: 'flex', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
            <button className="btn" onClick={() => void api.downloadProtocol(lastDraw.id)}>Скачать протокол</button>
            <button className="btn" onClick={() => void api.downloadResultsCsv(lastDraw.id)}>Скачать CSV</button>
          </div>
        </div>
      )}

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-title">
          <span>👥 Участники ({participants?.total ?? 0})</span>
          <button className="btn btn-sm" onClick={() => void load()} disabled={loading}>Обновить</button>
        </div>
        <div style={{ display: 'flex', gap: 8, marginBottom: 14 }}>
          <input className="input" placeholder="Поиск по ФИО, телефону или номерку" value={search}
            onChange={(e) => { setSearch(e.target.value); setPage(1) }} />
        </div>
        {loading ? <Spinner /> : participantRows.length === 0 ? (
          <Empty icon="👥" text="Участники пока не добавлены." />
        ) : (
          <div className="table-wrap">
            <table className="tbl">
              <thead><tr><th>Номерки</th><th>ФИО</th><th>Телефон</th><th>Активных</th><th>Статус</th><th>Действия</th></tr></thead>
              <tbody>{participantRows.map((participant) => <tr key={participant.id}>
                <td><div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                  {participant.tickets.map((ticket) => (
                    <button type="button" key={ticket.id}
                      className={`ticket-badge${ticket.is_active && participant.is_active ? '' : ' off'}`}
                      title={ticket.is_active ? 'Отменить номерок' : 'Вернуть номерок'}
                      disabled={busy || !participant.is_active}
                      onClick={() => void toggleTicket(participant, ticket)}>
                      {ticket.number}
                    </button>
                  ))}
                </div></td>
                <td>{participant.full_name}</td><td>{participant.phone}</td>
                <td>{participant.active_count}</td>
                <td>{participant.is_active ? <span className="badge badge-green">Активен</span> : <span className="badge badge-gray">Снят</span>}</td>
                <td><div style={{ display: 'flex', gap: 5, flexWrap: 'wrap' }}>
                  <button type="button" className="btn btn-sm" disabled={busy}
                    onClick={() => startEditParticipant(participant)}>Изменить</button>
                  <button type="button" className="btn btn-sm" disabled={busy}
                    onClick={() => void toggleParticipant(participant)}>
                    {participant.is_active ? 'Снять' : 'Вернуть'}
                  </button>
                  <button type="button" className="btn btn-sm btn-danger" disabled={busy}
                    onClick={() => setDeleteCandidate(participant)}>Удалить</button>
                </div></td>
              </tr>)}</tbody>
            </table>
          </div>
        )}
        {participants && participants.pages > 1 && (
          <div className="pager">
            <button className="btn btn-sm" disabled={page <= 1} onClick={() => setPage((p) => Math.max(1, p - 1))}>←</button>
            <span>Страница {participants.page} из {participants.pages}</span>
            <button className="btn btn-sm" disabled={page >= participants.pages} onClick={() => setPage((p) => Math.min(participants.pages, p + 1))}>→</button>
          </div>
        )}
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-title">📥 Импорт участников из CSV / Excel</div>
        <p className="hint">Ожидаемые столбцы: Номерок, ФИО, Телефон, Комментарий. Максимум 10 МБ и 50 000 строк.</p>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', marginTop: 10 }}>
          <input type="file" accept=".csv,.xlsx" disabled={busy || raffle.status !== 'active'}
            onChange={(event) => {
              setImportFile(event.target.files?.[0] || null)
              setImportPreview(null)
              setImportMessage('')
            }} />
          <button className="btn" type="button" disabled={!importFile || busy || raffle.status !== 'active'}
            onClick={() => void prepareImport()}>
            {busy ? 'Проверяем…' : 'Предпросмотр'}
          </button>
          {importPreview && <button className="btn btn-primary" type="button" disabled={busy}
            onClick={() => void applyImport()}>
            {busy ? 'Импортируем…' : 'Применить импорт'}
          </button>}
        </div>
        {importMessage && <div className="alert alert-success" style={{ marginTop: 12 }}>{importMessage}</div>}
        {importPreview && (
          <div style={{ marginTop: 12 }}>
            <div className="tag">
              Всего строк: {importPreview.total} · готово: {importPreview.ok} · дубликаты номерков: {importPreview.duplicate_ticket} · повторные телефоны: {importPreview.duplicate_phone} · ошибки: {importPreview.invalid}
            </div>
            <div className="table-wrap" style={{ marginTop: 8, maxHeight: 320, overflowY: 'auto' }}>
              <table className="tbl">
                <thead><tr><th>Строка</th><th>Номерок</th><th>ФИО</th><th>Статус</th><th>Комментарий</th></tr></thead>
                <tbody>{importPreview.items.slice(0, 100).map((item) => (
                  <tr key={item.row}>
                    <td>{item.row}</td><td>{item.ticket}</td><td>{item.name}</td>
                    <td>{item.status}</td><td>{item.messages.join(' ')}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            {importPreview.items.length > 100 && <div className="hint">Показаны первые 100 строк предпросмотра.</div>}
          </div>
        )}
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="card-title">История результатов</div>
        {history.length === 0 ? <Empty icon="🏆" text="Результатов пока нет." /> : history.map((draw) => (
          <div className="list-link" key={draw.id}>
            <div style={{ minWidth: 0 }}>
              <div className="ll-name">Розыгрыш #{draw.id} · победителей: {draw.winners.length}</div>
              <div className="tag">{draw.conducted_at} · номерков: {draw.tickets_count}</div>
              <div className="tag">{draw.winners.map((winner) => `№${winner.ticket_number} — ${winner.full_name}`).join('; ')}</div>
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
